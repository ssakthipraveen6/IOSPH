from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import re
import httpx

from sentinel.alerts.rules import AlertRule
from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.inventory.models import AppFile, NodeGroup
from sentinel.packs.base import (
    KeySignal,
    LicenceInfo,
    LogPattern,
    Member,
    PackCheck,
    Target,
    apply_log_pattern_overrides,
    apply_signal_overrides,
    load_log_patterns_yaml,
    load_rules_yaml,
    register_pack,
    resolve_targets,
    resolve_url_and_auth,
    safe_poll,
)
from sentinel.packs.jenkins.controllers import discover_controllers
from sentinel.packs.jenkins.signals import KEY_SIGNALS
from sentinel.stores.metrics import Sample

_WHY_LABEL_RE = re.compile(r"['\"]([^'\"]+)['\"]")


def _infer_tier(name: str) -> str:
    """Tier from the controller name (SENTINEL_JENKINS_TIER_PATTERNS, default aps/dev)."""
    from sentinel.packs.jenkins.agents import tier_of

    return tier_of(name)


def _extract_queue_label(item: dict) -> str:
    assigned = item.get("assignedLabel")
    if isinstance(assigned, dict) and assigned.get("name"):
        return str(assigned["name"])
    why = str(item.get("why") or "")
    m = _WHY_LABEL_RE.search(why)
    if m:
        return m.group(1)
    return "any"


def _poll_queue_and_computers(
    base_url: str,
    http: httpx.Client,
    headers: dict[str, str],
    auth: tuple[str, str] | None,
    labels: dict[str, str],
    now: datetime,
) -> list[Sample]:
    q_resp = http.get(
        f"{base_url}/queue/api/json?tree=items[blocked,stuck,buildable,inQueueSince,why,assignedLabel[name]]",
        headers=headers,
        auth=auth,
    )
    q_resp.raise_for_status()
    items = q_resp.json().get("items", [])
    blocked = sum(1 for i in items if i.get("blocked"))
    stuck = sum(1 for i in items if i.get("stuck"))

    now_ms = now.timestamp() * 1000.0
    oldest_s = 0.0
    q_labels: Counter[str] = Counter()
    for it in items:
        since = it.get("inQueueSince")
        if isinstance(since, (int, float)) and since > 0:
            age_s = max(0.0, (now_ms - float(since)) / 1000.0)
            if age_s > oldest_s:
                oldest_s = age_s
        q_labels[_extract_queue_label(it)] += 1

    c_resp = http.get(
        f"{base_url}/computer/api/json?tree=busyExecutors,totalExecutors,computer[offline,assignedLabels[name]]",
        headers=headers,
        auth=auth,
    )
    c_resp.raise_for_status()
    cdata = c_resp.json()
    comps = cdata.get("computer", [])
    offline = sum(1 for c in comps if c.get("offline"))
    online_by_label: Counter[str] = Counter()
    for c in comps:
        if c.get("offline"):
            continue
        for lbl in c.get("assignedLabels") or []:
            if isinstance(lbl, dict) and lbl.get("name"):
                online_by_label[str(lbl["name"])] += 1

    busy_exec = float(cdata.get("busyExecutors", 0))
    total_exec = float(cdata.get("totalExecutors", 0))
    busy_pct = (100.0 * busy_exec / total_exec) if total_exec > 0 else 0.0
    out = [
        Sample(dict(labels), 1.0, now, "pack_up"),
        Sample(dict(labels), float(len(items)), now, "jenkins_queue_length"),
        Sample(dict(labels), float(blocked), now, "jenkins_blocked_items"),
        Sample(dict(labels), float(stuck), now, "jenkins_stuck_items"),
        Sample(dict(labels), oldest_s, now, "jenkins_queue_oldest_seconds"),
        Sample(dict(labels), float(offline), now, "jenkins_offline_agents"),
        Sample(dict(labels), busy_exec, now, "jenkins_busy_executors"),
        Sample(dict(labels), total_exec, now, "jenkins_total_executors"),
        Sample(dict(labels), busy_pct, now, "jenkins_executors_busy_pct"),
    ]
    for lbl, cnt in q_labels.most_common(50):
        out.append(Sample({**labels, "label": lbl}, float(cnt), now, "jenkins_queue_by_label"))
    overflow = sum(cnt for _lbl, cnt in q_labels.most_common()[50:])
    if overflow > 0:
        out.append(Sample({**labels, "label": "other"}, float(overflow), now, "jenkins_queue_by_label"))
    for lbl, cnt in online_by_label.most_common(50):
        out.append(Sample({**labels, "label": lbl}, float(cnt), now, "jenkins_agents_online"))
    return out


class JenkinsPack:
    """CloudBees Jenkins app pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(
                id=s.id,
                title=s.title,
                promql=s.promql.replace("%s", app.app),
                unit=s.unit,
                direction=s.direction,
                warn=s.warn,
                crit=s.crit,
                pinned=s.pinned,
                source=s.source,
            )
            for s in KEY_SIGNALS
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(
            load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"),
            app,
        )

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return PackCheck(True, "not_configured", "No Jenkins URL configured")
        resp = http.get(f"{base}/api/json?tree=mode", headers=headers, auth=auth)
        ok = resp.status_code == 200
        return PackCheck(ok, "ok" if ok else "error", f"HTTP {resp.status_code}")

    def poll(
        self,
        app: AppFile,
        http: httpx.Client,
        get_secret: Callable[[str], str],
        breakers: BreakerRegistry | None = None,
    ) -> list[Sample]:
        targets = resolve_targets(app, get_secret, role="operations_center")
        if not targets:
            # Single-URL Jenkins fallback only: never treat every url component (e.g. stg-url) as an OC.
            targets = [t for t in resolve_targets(app, get_secret) if t.id == "url"]
        if not targets:
            return []
        all_samples: list[Sample] = []
        for t in targets:
            oc_id = t.labels.get("oc") or t.instance or t.id
            oc_labels = {"sentinel_app": app.app, "oc": oc_id}
            discovered_holder: list = []

            def _do_oc(target: Target = t, labels: dict[str, str] = oc_labels, holder: list = discovered_holder) -> list[Sample]:
                now = datetime.now(timezone.utc)
                samples = _poll_queue_and_computers(target.url, http, target.headers, target.auth, labels, now)
                try:
                    found = discover_controllers(target.url, http, target.headers, target.auth)
                except (httpx.HTTPError, ValueError):
                    found = []  # not an Operations Center, or the tree call failed: skip, the rest still counts
                holder.extend(found)
                ctl_samples: list[Sample] = []
                if found:
                    ctl_samples.append(Sample(dict(labels), float(len(found)), now, "jenkins_controllers_total"))
                    ctl_samples.append(
                        Sample(dict(labels), float(sum(1 for c in found if c.state == "online")), now, "jenkins_controllers_online")
                    )
                    for c in found:
                        tier = _infer_tier(c.name)
                        ctl_samples.append(
                            Sample(
                                {**labels, "controller": c.name, "tier": tier, "state": c.state},
                                1.0 if c.state == "online" else 0.0,
                                now,
                                "jenkins_controller_up",
                            )
                        )
                return ctl_samples + samples

            all_samples.extend(safe_poll(app, t.url, _do_oc, breakers=breakers, target=t))

            from sentinel.packs.jenkins.agents import tuning

            online_ctls = [c for c in discovered_holder if c.state == "online" and c.endpoint][: tuning()["max_controllers"]]
            if online_ctls:
                def _poll_one_ctl(c) -> list[Sample]:
                    tier = _infer_tier(c.name)
                    ctl_labels = {"sentinel_app": app.app, "oc": oc_id, "controller": c.name, "tier": tier}
                    ctl_target = Target(
                        id=t.id,
                        url=c.endpoint,
                        headers=t.headers,
                        auth=t.auth,
                        region=t.region,
                        role="controller",
                        instance=c.name,
                        env=t.env,
                        labels=ctl_labels,
                    )
                    return safe_poll(
                        app,
                        c.endpoint,
                        lambda: _poll_queue_and_computers(c.endpoint, http, t.headers, t.auth, ctl_labels, datetime.now(timezone.utc)),
                        breakers=breakers,
                        target=ctl_target,
                    )

                with ThreadPoolExecutor(max_workers=min(tuning()["workers"], len(online_ctls))) as pool:
                    for res in pool.map(_poll_one_ctl, online_ctls):
                        all_samples.extend(res)
        return all_samples

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/api/json?tree=mode", headers=headers, auth=auth)
        ver = resp.headers.get("X-Jenkins")
        return {"jenkins": ver} if ver else None

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        return None

    def counts(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, int] | None:
        """Number of controllers the Operations Center manages (none for a plain Jenkins)."""
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        found = discover_controllers(base, http, headers, auth)
        return {"controllers": len(found)} if found else None

    def group_members(
        self,
        app: AppFile,
        group: NodeGroup,
        http: httpx.Client,
        get_secret: Callable[[str], str],
    ) -> list[Member] | None:
        targets = resolve_targets(app, get_secret)
        chosen = None
        if group.parent:
            chosen = next((t for t in targets if t.id == group.parent or t.instance == group.parent), None)
        if chosen is not None:
            base, headers, auth = chosen.url, chosen.headers, chosen.auth
        else:
            base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        if group.role == "controller":
            # Controllers come from the Operations Center, with their names and status.
            try:
                found = discover_controllers(base, http, headers, auth)
            except (httpx.HTTPError, ValueError):
                found = []
            if found:
                return [
                    Member(
                        name=c.name,
                        state="online" if c.state == "online" else "offline",
                        labels={"state": c.state, **({"url": c.endpoint} if c.endpoint else {})},
                    )
                    for c in found
                ]
        if group.role not in ("controller", "operations_center"):
            # Build agents connect to any controller of any OC: read them all (cached 2 min).
            from sentinel.packs.jenkins.agents import scan_agents

            scan = scan_agents(app, http, get_secret)
            if not scan.configured:
                return None
            if not scan.agents and scan.errors:
                raise httpx.HTTPError("; ".join(scan.errors[:3]))
            out: list[Member] = []
            seen: dict[str, int] = {}  # one host on two controllers is one agent (the agent map flags it)
            for a in scan.agents:
                if group.parent and group.parent not in (a["oc"], a["controller"]):
                    continue  # group limited to one OC or controller (node group "parent")
                labels = [x for x in a["labels"].split(",") if x]
                if labels and group.id not in labels and (group.os is None or group.os not in labels):
                    continue
                if a["agent"] in seen:
                    m = out[seen[a["agent"]]]
                    if m.state == "offline" and a["state"] != "offline":
                        m.state = a["state"]  # type: ignore[assignment]
                    continue
                seen[a["agent"]] = len(out)
                out.append(Member(name=a["agent"], state=a["state"],  # type: ignore[arg-type]
                                  labels={"controller": a["controller"], "oc": a["oc"], "tier": a["tier"],
                                          **({"labels": a["labels"]} if a["labels"] else {})}))
            return out
        resp = http.get(
            f"{base}/computer/api/json?tree=computer[displayName,offline,idle,temporarilyOffline,assignedLabels[name]]",
            headers=headers,
            auth=auth,
        )
        resp.raise_for_status()
        members: list[Member] = []
        for comp in resp.json().get("computer", []):
            labels = [lbl.get("name", "") for lbl in comp.get("assignedLabels", []) if isinstance(lbl, dict)]
            if group.role in ("controller", "operations_center"):
                if not any(x in ("master", "built-in", "controller") for x in labels) and "Built-In" not in str(comp.get("displayName", "")):
                    continue
            elif labels and group.id not in labels and (group.os is None or group.os not in labels):
                continue
            if comp.get("offline") or comp.get("temporarilyOffline"):
                state = "offline"
            elif comp.get("idle"):
                state = "idle"
            else:
                state = "busy"
            members.append(
                Member(
                    name=str(comp.get("displayName", "unknown")),
                    state=state,
                    labels={"labels": ",".join(labels)} if labels else {},
                )
            )
        return members


register_pack("jenkins", JenkinsPack())
