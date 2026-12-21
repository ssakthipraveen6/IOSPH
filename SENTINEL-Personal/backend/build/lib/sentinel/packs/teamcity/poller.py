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
from sentinel.stores.metrics import Sample


class TeamCityPack:
    """JetBrains TeamCity app pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id="queue_length", title="Queue length", promql=f'max(teamcity_build_queue{{sentinel_app="{app.app}"}})', unit="items", warn=20, crit=50),
            KeySignal(id="agents_connected_pct", title="Agents connected vs expected", promql=f'100 * sum(sentinel_group_members{{sentinel_app="{app.app}",state="online"}}) / clamp_min(sum(sentinel_group_expected{{sentinel_app="{app.app}"}}), 1)', unit="%", direction="lower_is_worse", warn=90, crit=75),
            KeySignal(id="build_failure_rate", title="Build failure rate", promql=f'avg(teamcity_build_failure_rate{{sentinel_app="{app.app}"}}) * 100', unit="%", warn=15, crit=30),
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"), app)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return PackCheck(True, "not_configured", "No TeamCity URL configured")
        resp = http.get(f"{base}/app/rest/server", headers={"Accept": "application/json", **headers}, auth=auth)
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
        hdrs = {"Accept": "application/json", **headers}

        def _do() -> list[Sample]:
            now = datetime.now(timezone.utc)
            q_resp = http.get(f"{base}/app/rest/buildQueue?fields=count", headers=hdrs, auth=auth)
            q_resp.raise_for_status()
            a_resp = http.get(
                f"{base}/app/rest/agents?locator=connected:false,authorized:true&fields=count",
                headers=hdrs,
                auth=auth,
            )
            a_resp.raise_for_status()
            labels = {"sentinel_app": app.app}
            return [
                Sample(dict(labels), 1.0, now, "pack_up"),
                Sample(dict(labels), float(q_resp.json().get("count", 0)), now, "teamcity_build_queue"),
                Sample(dict(labels), float(a_resp.json().get("count", 0)), now, "teamcity_offline_agents"),
            ]

        return safe_poll(app, base, _do, breakers=breakers)

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/app/rest/server", headers={"Accept": "application/json", **headers}, auth=auth)
        resp.raise_for_status()
        ver = resp.json().get("version")
        return {"teamcity": str(ver)} if ver else None

    def counts(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, int] | None:
        """Number of TeamCity projects, not counting the hidden <Root project>."""
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(
            f"{base}/app/rest/projects?fields=count,project(id)",
            headers={"Accept": "application/json", **headers},
            auth=auth,
        )
        resp.raise_for_status()
        data = resp.json()
        projects = data.get("project") or []
        n = len(projects) if projects else int(data.get("count", 0))
        return {"projects": max(0, n - sum(1 for p in projects if p.get("id") == "_Root"))}

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(
            f"{base}/app/rest/server/licensingData",
            headers={"Accept": "application/json", **headers},
            auth=auth,
        )
        resp.raise_for_status()
        data = resp.json()
        max_agents = int(data.get("maxAgents", 0))
        agents_left = int(data.get("agentsLeft", 0))
        return LicenceInfo(
            product="TeamCity",
            days_left=0,
            seats_used=max(0, max_agents - agents_left),
            seats_total=max_agents,
            source="api",
        )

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
        resp = http.get(
            f"{base}/app/rest/agents?locator=authorized:true&fields=agent(name,connected,enabled,authorized)",
            headers={"Accept": "application/json", **headers},
            auth=auth,
        )
        resp.raise_for_status()
        return [
            Member(
                name=str(ag.get("name", "unknown")),
                state="online" if ag.get("connected") else "offline",
            )
            for ag in resp.json().get("agent", [])
        ]


register_pack("teamcity", TeamCityPack())
