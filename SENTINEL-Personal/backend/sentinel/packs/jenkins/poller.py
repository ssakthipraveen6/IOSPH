from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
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
    apply_log_pattern_overrides,
    apply_signal_overrides,
    load_log_patterns_yaml,
    load_rules_yaml,
    register_pack,
    resolve_url_and_auth,
    safe_poll,
)
from sentinel.packs.jenkins.controllers import discover_controllers
from sentinel.packs.jenkins.signals import KEY_SIGNALS
from sentinel.stores.metrics import Sample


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
        base, headers, auth = resolve_url_and_auth(app, get_secret)

        def _do() -> list[Sample]:
            now = datetime.now(timezone.utc)
            q_resp = http.get(f"{base}/queue/api/json?tree=items[blocked,stuck,buildable]", headers=headers, auth=auth)
            q_resp.raise_for_status()
            items = q_resp.json().get("items", [])
            blocked = sum(1 for i in items if i.get("blocked"))
            stuck = sum(1 for i in items if i.get("stuck"))

            c_resp = http.get(
                f"{base}/computer/api/json?tree=busyExecutors,totalExecutors,computer[offline]",
                headers=headers,
                auth=auth,
            )
            c_resp.raise_for_status()
            cdata = c_resp.json()
            offline = sum(1 for c in cdata.get("computer", []) if c.get("offline"))

            labels = {"sentinel_app": app.app}
            ctl_samples: list[Sample] = []
            try:
                found = discover_controllers(base, http, headers, auth)
            except (httpx.HTTPError, ValueError):
                found = []  # not an Operations Center, or the tree call failed: skip, the rest still counts
            if found:
                ctl_samples.append(Sample(dict(labels), float(len(found)), now, "jenkins_controllers_total"))
                ctl_samples.append(
                    Sample(dict(labels), float(sum(1 for c in found if c.state == "online")), now, "jenkins_controllers_online")
                )
                for c in found:
                    ctl_samples.append(
                        Sample({**labels, "controller": c.name, "state": c.state}, 1.0 if c.state == "online" else 0.0, now, "jenkins_controller_up")
                    )
            return ctl_samples + [
                Sample(dict(labels), 1.0, now, "pack_up"),
                Sample(dict(labels), float(len(items)), now, "jenkins_queue_length"),
                Sample(dict(labels), float(blocked), now, "jenkins_blocked_items"),
                Sample(dict(labels), float(stuck), now, "jenkins_stuck_items"),
                Sample(dict(labels), float(offline), now, "jenkins_offline_agents"),
                Sample(dict(labels), float(cdata.get("busyExecutors", 0)), now, "jenkins_busy_executors"),
                Sample(dict(labels), float(cdata.get("totalExecutors", 0)), now, "jenkins_total_executors"),
            ]

        return safe_poll(app, base, _do, breakers=breakers)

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
