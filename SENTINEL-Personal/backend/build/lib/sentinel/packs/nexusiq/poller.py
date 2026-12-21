from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
import httpx
from urllib.parse import urlparse

from sentinel.alerts.rules import AlertRule
from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.inventory.models import AppFile
from sentinel.packs.base import (
    KeySignal,
    _apply_target_labels,
    LicenceInfo,
    LogPattern,
    PackCheck,
    apply_log_pattern_overrides,
    apply_signal_overrides,
    http_check,
    load_log_patterns_yaml,
    load_rules_yaml,
    register_pack,
    resolve_targets,
    resolve_url_and_auth,
    safe_poll,
)
from sentinel.stores.metrics import Sample


def _healthcheck(http: httpx.Client, base: str, target, node_labels: dict, now: datetime) -> list[Sample]:
    """Dropwizard admin ``/healthcheck`` on the admin port: 200 = all healthy, 500 = some unhealthy
    (same JSON body). ``nexusiq_healthcheck_reachable`` says whether the admin port answered."""
    lb = {"sentinel_app": node_labels["sentinel_app"], "node": node_labels["node"]}
    try:
        resp = http.get(f"{base.rstrip('/')}/healthcheck", headers=target.headers, auth=target.auth, timeout=10.0)
    except httpx.HTTPError:
        return [Sample(dict(lb), 0.0, now, "nexusiq_healthcheck_reachable")]
    out = [Sample(dict(lb), 1.0 if resp.status_code in (200, 500) else 0.0, now, "nexusiq_healthcheck_reachable")]
    if resp.status_code not in (200, 500):
        return out
    try:
        data = resp.json()
    except ValueError:
        return out
    if isinstance(data, dict):
        for name, val in data.items():
            if isinstance(val, dict) and "healthy" in val:
                out.append(Sample({**lb, "check": str(name)}, 1.0 if val.get("healthy") else 0.0, now,
                                  "nexusiq_healthcheck_ok"))
    return out



def _node_targets(targets: list) -> list:
    """Targets to poll as Nexus IQ nodes.

    A URL component with ``role: vip`` (the load-balanced address) is polled as a node only while
    no node URL of the same env is filled in; once the node URLs are set it would only repeat
    whichever node the VIP sends to and break the active/passive view.
    """
    node_envs = {t.env for t in targets if t.role != "vip"}
    return [t for t in targets if t.role != "vip" or t.env not in node_envs]

class NexusIqPack:
    """Sonatype Nexus IQ app pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id="eval_time_p95", title="Evaluation time p95", promql=f'avg(nexusiq_eval_duration_ms{{sentinel_app="{app.app}"}})', unit="ms", warn=5000, crit=15000),
            KeySignal(id="policy_eval_errors", title="Policy eval errors", promql=f'sum(rate(nexusiq_eval_errors_total{{sentinel_app="{app.app}"}}[5m]))', unit="/s", warn=1, crit=5),
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"), app)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        return http_check(app, http, get_secret, "/ping", "No Nexus IQ URL configured")

    def poll(
        self,
        app: AppFile,
        http: httpx.Client,
        get_secret: Callable[[str], str],
        breakers: BreakerRegistry | None = None,
    ) -> list[Sample]:
        targets = _node_targets(resolve_targets(app, get_secret))
        if not targets:
            return []
        all_samples: list[Sample] = []
        comps = {c.id: c for c in app.components}
        for t in targets:
            node_name = t.instance or t.id
            role = t.role or "primary"
            t.labels.setdefault("node", node_name)
            t.labels.setdefault("role", role)
            parsed = urlparse(t.url)
            # The Avi pool member name for this node (rules join on it): label avi_member, else the URL host.
            member = t.labels.get("avi_member") or (parsed.hostname or "")
            node_labels = {"sentinel_app": app.app, "node": node_name, "role": role, "member": member}
            comp = comps.get(t.id)
            admin_port = (comp.admin_port if comp is not None else None) or 8071
            hc_base = t.labels.get("admin_url") or f"{parsed.scheme}://{parsed.hostname}:{admin_port}"

            def _do(target=t, nl=node_labels, hc=hc_base) -> list[Sample]:
                now = datetime.now(timezone.utc)
                resp = http.get(f"{target.url}/ping", headers=target.headers, auth=target.auth)
                resp.raise_for_status()
                out = [
                    Sample({"sentinel_app": app.app}, 1.0, now, "pack_up"),
                    Sample(dict(nl), 1.0, now, "nexusiq_node_up"),
                ]
                out.extend(_healthcheck(http, hc, target, nl, now))
                return out

            res = safe_poll(app, t.url, _do, breakers=breakers, target=t)
            if not any(s.name == "nexusiq_node_up" for s in res):
                # Unreachable, 401, breaker open: the node is down for failover purposes.
                # Same target labels as a real sample (instance, region, staging scope).
                res.extend(_apply_target_labels(
                    [Sample({**node_labels, **{k: v for k, v in t.labels.items() if k not in node_labels}},
                            0.0, datetime.now(timezone.utc), "nexusiq_node_up")],
                    t, service=app.service or app.app))
            all_samples.extend(res)
        return all_samples

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        try:
            resp = http.get(f"{base}/api/v2/product/version", headers=headers, auth=auth)
            if resp.status_code != 200:
                return None
            ver = resp.json().get("version")
            return {"nexusiq": str(ver)} if ver else None
        except (httpx.HTTPError, ValueError):
            return None

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        return None


register_pack("nexusiq", NexusIqPack())
