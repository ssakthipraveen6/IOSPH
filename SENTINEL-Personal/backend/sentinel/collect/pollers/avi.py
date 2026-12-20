from datetime import datetime, timezone
import logging
from pathlib import Path
import ssl
from urllib.parse import urlsplit

import httpx

from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.inventory.models import Component
from sentinel.net import make_client
from sentinel.stores.metrics import Sample

logger = logging.getLogger(__name__)


class AviController:
    """Client for VMware Avi Load Balancer REST API."""

    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        http: httpx.Client | None = None,
        verify: bool | str | ssl.SSLContext = True,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self._http = http or make_client(timeout=10.0, verify=verify)
        self._logged_in = False
        self._vs_cache: list[dict] | None = None
        self._cert_cache: dict[str, dict] = {}

    def login(self) -> None:
        resp = self._http.post(
            f"{self.base_url}/login",
            json={"username": self.username, "password": self.password},
        )
        resp.raise_for_status()
        self._logged_in = True

    def _get(self, path: str) -> httpx.Response:
        # Read-only GETs; the session cookie from /login is kept by the client.
        if not self._logged_in:
            self.login()
        resp = self._http.get(f"{self.base_url}{path}")
        if resp.status_code == 401:
            self.login()
            resp = self._http.get(f"{self.base_url}{path}")
        resp.raise_for_status()
        return resp

    def _get_all(self, path: str) -> list[dict]:
        """Every object of a collection: Avi pages lists and gives the next page's URL in ``next``."""
        results: list[dict] = []
        url = f"{path}{'&' if '?' in path else '?'}page_size=200"
        for _ in range(100):
            body = self._get(url).json()
            results.extend(r for r in body.get("results", []) if isinstance(r, dict))
            nxt = body.get("next")
            if not nxt:
                break
            parts = urlsplit(str(nxt))
            url = parts.path + (f"?{parts.query}" if parts.query else "")
        return results

    def list_virtual_services(self) -> list[dict]:
        """GET /api/virtualservice-inventory, all pages; read once per poll."""
        if self._vs_cache is None:
            self._vs_cache = self._get_all("/api/virtualservice-inventory")
        return self._vs_cache

    def vs_metrics(self, uuid: str) -> dict:
        """Newest value of each VS_METRICS metric (5-minute step) of a virtual service: {metric id: value}."""
        body = self._get(
            f"/api/analytics/metrics/virtualservice/{uuid}?metric_id={','.join(VS_METRICS)}&step=300&limit=1"
        ).json()
        out: dict[str, float] = {}
        for series in body.get("series", []) or []:
            header = series.get("header") or {}
            name = header.get("name") or body.get("metric_id")
            points = [d for d in series.get("data") or [] if not d.get("is_null") and d.get("value") is not None]
            if name and points:
                out[str(name)] = float(points[-1]["value"])
        return out

    def pool_runtime(self, vs: dict) -> tuple[int, int, list[tuple[str, str, float]]]:
        """(servers up, servers, [(pool, member, up), ...]) from /api/pool-inventory/<uuid> runtime."""
        up = total = 0
        members: list[tuple[str, str, float]] = []
        for ref in vs_pool_uuids(vs):
            body = self._get(f"/api/pool-inventory/{ref}").json()
            cfg = body.get("config") if isinstance(body.get("config"), dict) else {}
            pool_name = str(cfg.get("name") or body.get("name") or ref)
            rt = body.get("runtime") or {}
            up += int(rt.get("num_servers_up") or 0)
            total += int(rt.get("num_servers") or 0)
            raw_members = rt.get("members") or rt.get("servers") or body.get("members") or body.get("servers") or []
            for m in raw_members:
                if not isinstance(m, dict):
                    continue
                member = m.get("hostname") or (m.get("ip") or {}).get("addr") or m.get("name")
                if not member:
                    continue
                state = _member_oper_state(m)
                is_up = _member_is_up(state, m.get("enabled"))
                members.append((pool_name, str(member), 1.0 if is_up else 0.0))
        return up, total, members

    def pool_counts(self, vs: dict) -> tuple[int, int]:
        """(servers up, servers) over the pools of a virtual service, from /api/pool-inventory/<uuid> runtime."""
        up, total, _ = self.pool_runtime(vs)
        return up, total

    def certificates(self, vs_uuid: str) -> list[dict]:
        """Server certificates of a virtual service: [{name, fingerprint, subject, not_after, sig_alg}]."""
        cfg = self._get(f"/api/virtualservice/{vs_uuid}?fields=ssl_key_and_certificate_refs").json()
        out: list[dict] = []
        for ref in cfg.get("ssl_key_and_certificate_refs") or []:
            cert_uuid = _uuid_from_ref(str(ref), "sslkeyandcertificate")
            if not cert_uuid:
                continue
            if cert_uuid not in self._cert_cache:
                obj = self._get(f"/api/sslkeyandcertificate/{cert_uuid}").json()
                c = obj.get("certificate") or {}
                self._cert_cache[cert_uuid] = {
                    "name": str(obj.get("name") or cert_uuid),
                    "fingerprint": str(c.get("fingerprint") or ""),
                    "subject": str((c.get("subject") or {}).get("common_name") or ""),
                    "not_after": str(c.get("not_after") or ""),
                    "sig_alg": str(c.get("signature_algorithm") or ""),
                }
            out.append(self._cert_cache[cert_uuid])
        return out

    def pool_member_states(self, vs: dict) -> list[tuple[str, bool]]:
        """(member, enabled in the pool config) for every server behind a virtual service.

        Same ``/api/pool/<uuid>`` object as ``pool_members``; ``servers[].enabled`` defaults to
        true. An active/passive pair (Nexus IQ) keeps the passive node disabled, so this says
        which node takes traffic and warns when both are enabled."""
        out: list[tuple[str, bool]] = []
        seen: set[str] = set()
        for ref in vs_pool_uuids(vs):
            body = self._get(f"/api/pool/{ref}").json()
            for srv in body.get("servers", []) or []:
                name = srv.get("hostname") or (srv.get("ip") or {}).get("addr")
                if name and str(name) not in seen:
                    seen.add(str(name))
                    out.append((str(name), srv.get("enabled", True) is not False))
        return out

    def pool_members(self, vs: dict) -> list[str]:
        """Host name (or IP when no name is set) of every server in the pools behind a virtual service.

        Reads ``/api/pool/<uuid>``: ``servers[].hostname`` and ``servers[].ip.addr`` (Avi pool object).
        """
        members: list[str] = []
        for ref in vs_pool_uuids(vs):
            body = self._get(f"/api/pool/{ref}").json()
            for srv in body.get("servers", []) or []:
                name = srv.get("hostname") or (srv.get("ip") or {}).get("addr")
                if name and name not in members:
                    members.append(str(name))
        return members


# Avi analytics metric ids read for each virtual service.
VS_METRICS = ("l7_client.avg_client_txn_latency", "l7_client.avg_error_responses", "l7_client.pct_response_errors")


def vs_name(vs: dict) -> str:
    """Name of a virtual service: under ``config`` in /api/virtualservice-inventory."""
    cfg = vs.get("config") if isinstance(vs.get("config"), dict) else {}
    return str(cfg.get("name") or vs.get("name") or "")


def vs_uuid(vs: dict) -> str:
    cfg = vs.get("config") if isinstance(vs.get("config"), dict) else {}
    return str(vs.get("uuid") or cfg.get("uuid") or "")


def vs_pool_uuids(vs: dict) -> list[str]:
    """Pool uuids of a virtual service: inventory ``pools`` (uuids, refs or objects), else ``config.pool_ref``."""
    cfg = vs.get("config") if isinstance(vs.get("config"), dict) else {}
    refs: list[str] = []
    for pool in vs.get("pools") or []:
        if isinstance(pool, dict):
            ref = pool.get("uuid") or _uuid_from_ref(str(pool.get("url") or pool.get("pool_ref") or ""))
        else:
            ref = _uuid_from_ref(str(pool)) if "/api/" in str(pool) else str(pool)
        if ref and ref not in refs:
            refs.append(ref)
    if not refs and cfg.get("pool_ref"):
        ref = _uuid_from_ref(str(cfg["pool_ref"]))
        if ref:
            refs.append(ref)
    return refs


def cert_days_left(not_after: str, now: datetime) -> float | None:
    """Days until an Avi certificate's not_after ("2027-03-01 12:00:00", ISO, or "Mar  1 12:00:00 2027 GMT")."""
    text = (not_after or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = datetime.strptime(" ".join(text.removesuffix("GMT").split()), "%b %d %H:%M:%S %Y")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (dt - now).total_seconds() / 86400.0


def vs_addresses(vs: dict) -> list[str]:
    """VIP addresses of a virtual service: ``vip[].ip_address.addr`` and ``floating_ip.addr``.

    Reads the object as returned by /api/virtualservice-inventory (flat or under ``config``).
    Field names not yet checked against your controller version.
    """
    cfg = vs.get("config") if isinstance(vs.get("config"), dict) else vs
    out: list[str] = []
    for vip in (cfg.get("vip") or vs.get("vip") or []):
        if not isinstance(vip, dict):
            continue
        for key in ("ip_address", "floating_ip", "ip6_address"):
            addr = (vip.get(key) or {}).get("addr")
            if addr and addr not in out:
                out.append(str(addr))
    return out


def _member_oper_state(member: dict) -> str:
    oper = member.get("oper_status")
    if isinstance(oper, dict):
        state = oper.get("state")
        if state is not None:
            return str(state).strip().upper()
    elif isinstance(oper, str):
        return oper.strip().upper()
    for key in ("state", "status"):
        val = member.get(key)
        if val is not None:
            return str(val).strip().upper()
    return ""


def _member_is_up(state: str, enabled: object = None) -> bool:
    if enabled is False:
        return False
    return state in {"OPER_UP", "UP", "ENABLED_UP", "ENABLED-UP", "OPER_ENABLED_UP"}


def _uuid_from_ref(ref: str, kind: str = "pool") -> str:
    """Last part of an Avi object URL such as https://ctrl/api/pool/pool-1234#name."""
    ref = ref.split("#", 1)[0].split("?", 1)[0].rstrip("/")
    return ref.rsplit("/", 1)[-1] if f"/api/{kind}/" in ref else ""


def discover_pool_members(
    component: Component, controller: AviController, virtual_services: list[dict] | None = None,
) -> dict[str, list[str]]:
    """Pool members of each virtual service the component names: {vs name: [member, ...]}."""
    targets = set(component.hosts) if component.hosts else {component.name}
    out: dict[str, list[str]] = {}
    vs_list = virtual_services if virtual_services is not None else controller.list_virtual_services()
    for vs in vs_list:
        name = vs_name(vs)
        if name in targets:
            out[name] = controller.pool_members(vs)
    return out


def poll_avi(
    component: Component,
    controller: AviController,
    now: datetime | None = None,
    breakers: BreakerRegistry | None = None,
) -> list[Sample]:
    """Poll Avi virtual services matching the component."""
    ts = now or datetime.now(timezone.utc)

    def _run() -> list[Sample]:
        samples: list[Sample] = []
        targets = set(component.hosts) if component.hosts else {component.name}

        for vs in controller.list_virtual_services():
            name = vs_name(vs)
            if targets and name not in targets:
                continue
            uuid = vs_uuid(vs)
            state = ((vs.get("runtime") or {}).get("oper_status") or {}).get("state", "")
            base_labels = {"sentinel_component": component.id, "vs": name}

            def add(metric: str, value: float, **extra: str) -> None:
                samples.append(Sample(labels={**base_labels, **extra}, value=float(value), at=ts, name=metric))

            add("avi_vs_up", 1.0 if state == "OPER_UP" else 0.0)
            health = (vs.get("health_score") or {}).get("health_score")
            if isinstance(health, (int, float)):
                add("avi_vs_health_score", health)
            up, total, member_states = controller.pool_runtime(vs)
            add("avi_pool_members_up", up)
            add("avi_pool_members_total", total)
            for pool_name, member, is_up in member_states:
                add("avi_pool_member_up", is_up, pool=pool_name, member=member)
            try:
                for member, enabled in controller.pool_member_states(vs):
                    add("avi_pool_member_enabled", 1.0 if enabled else 0.0, member=member)
            except httpx.HTTPError as exc:
                logger.warning("Avi pool members of %s not read: %s", name, exc)
            if uuid:
                try:
                    metrics = controller.vs_metrics(uuid)
                except httpx.HTTPError as exc:  # analytics off or not allowed: keep the state samples
                    logger.warning("Avi metrics of %s not read: %s", name, exc)
                    metrics = {}
                if "l7_client.avg_client_txn_latency" in metrics:
                    add("avi_vs_response_ms", metrics["l7_client.avg_client_txn_latency"])
                if "l7_client.avg_error_responses" in metrics:
                    add("avi_vs_errors_per_s", metrics["l7_client.avg_error_responses"])
                if "l7_client.pct_response_errors" in metrics:
                    add("avi_vs_error_pct", metrics["l7_client.pct_response_errors"])
                try:
                    certs = controller.certificates(uuid)
                except httpx.HTTPError as exc:  # the read-only user may not see certificates
                    logger.warning("Avi certificates of %s not read: %s", name, exc)
                    certs = []
                for cert in certs:
                    days = cert_days_left(cert["not_after"], ts)
                    if days is not None:
                        add("avi_cert_days_left", days, cert=cert["subject"] or cert["name"],
                            fingerprint=cert["fingerprint"], sig_alg=cert["sig_alg"])
        return samples

    if breakers is not None:
        return breakers.run("avi", controller.base_url, component, ts, _run)
    return _run()


_SECRET_KEYS = {"key", "key_passphrase", "key_params", "password", "private_key"}


def _strip_secrets(obj: object) -> object:
    if isinstance(obj, dict):
        return {k: ("<removed>" if k in _SECRET_KEYS else _strip_secrets(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_strip_secrets(v) for v in obj]
    return obj


def capture_avi(base_url: str, user: str, password: str, http: httpx.Client, out: Path, vs: str | None = None) -> list[Path]:
    """Save one answer of every Avi call the poller makes (private keys removed), to check field names."""
    import json

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    ctrl = AviController(base_url, user, password, http=http)
    written: list[Path] = []

    def save(name: str, path: str) -> dict:
        try:
            body = ctrl._get(path).json()
        except httpx.HTTPError as exc:
            body = {"error": str(exc)}
        target = out / f"{name}.json"
        target.write_text(json.dumps(_strip_secrets(body), indent=2), encoding="utf-8")
        written.append(target)
        return body if isinstance(body, dict) else {}

    inv = save("virtualservice-inventory", "/api/virtualservice-inventory?page_size=200")
    results = inv.get("results") or []
    chosen = next((r for r in results if not vs or vs_name(r) == vs), None)
    if chosen is None:
        return written
    uuid = vs_uuid(chosen)
    for pool in vs_pool_uuids(chosen)[:1]:
        save(f"pool-inventory-{pool}", f"/api/pool-inventory/{pool}")
        save(f"pool-{pool}", f"/api/pool/{pool}")
    if uuid:
        save(f"metrics-{uuid}", f"/api/analytics/metrics/virtualservice/{uuid}?metric_id={','.join(VS_METRICS)}&step=300&limit=1")
        cfg = save(f"virtualservice-{uuid}", f"/api/virtualservice/{uuid}?fields=ssl_key_and_certificate_refs")
        for ref in (cfg.get("ssl_key_and_certificate_refs") or [])[:1]:
            cert = _uuid_from_ref(str(ref), "sslkeyandcertificate")
            if cert:
                save(f"sslkeyandcertificate-{cert}", f"/api/sslkeyandcertificate/{cert}")
    return written
