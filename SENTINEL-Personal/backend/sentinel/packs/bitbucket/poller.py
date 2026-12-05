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


class BitbucketPack:
    """Atlassian Bitbucket Data Center app pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id="clone_fetch_latency", title="Clone/fetch latency", promql=f'avg(bitbucket_git_clone_duration_ms{{sentinel_app="{app.app}"}})', unit="ms", warn=5000, crit=15000),
            KeySignal(id="hosting_tickets_in_use", title="Hosting tickets in use", promql=f'max(bitbucket_hosting_tickets_active{{sentinel_app="{app.app}"}})', unit="tickets", warn=80, crit=95),
            KeySignal(id="mirror_sync_lag", title="Mirror sync lag", promql=f'max(bitbucket_mirror_sync_lag_seconds{{sentinel_app="{app.app}"}})', unit="s", warn=60, crit=300),
            KeySignal(id="opensearch_index_health", title="OpenSearch index health", promql=f'min(bitbucket_opensearch_up{{sentinel_app="{app.app}"}})', unit="", direction="lower_is_worse", warn=1, crit=1),
            KeySignal(id="active_users", title="Active users", promql=f'max(bitbucket_active_users{{sentinel_app="{app.app}"}})', unit="users"),
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"), app)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return PackCheck(True, "not_configured", "No Bitbucket URL configured")
        resp = http.get(f"{base}/status", headers=headers, auth=auth)
        state = resp.json().get("state") if resp.status_code == 200 else None
        ok = resp.status_code == 200 and state == "RUNNING"
        return PackCheck(ok, "ok" if ok else "error", f"state={state or resp.status_code}")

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
            resp = http.get(f"{base}/status", headers=headers, auth=auth)
            resp.raise_for_status()
            up = 1.0 if resp.json().get("state") == "RUNNING" else 0.0
            return [Sample({"sentinel_app": app.app}, up, now, "pack_up")]

        return safe_poll(app, base, _do, breakers=breakers)

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/rest/api/1.0/application-properties", headers=headers, auth=auth)
        resp.raise_for_status()
        ver = resp.json().get("version")
        return {"bitbucket": str(ver)} if ver else None

    def counts(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, int] | None:
        """Number of repositories the monitoring account can see (give it read on all projects)."""
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        total, start = 0, 0
        for _ in range(500):  # 500 pages of 1000 = 500k repositories, a safe upper bound
            resp = http.get(f"{base}/rest/api/1.0/repos", params={"limit": 1000, "start": start}, headers=headers, auth=auth)
            resp.raise_for_status()
            page = resp.json()
            total += len(page.get("values", []))
            if page.get("isLastPage", True) or "nextPageStart" not in page:
                break
            start = int(page["nextPageStart"])
        return {"repositories": total}

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/rest/api/1.0/admin/license", headers=headers, auth=auth)
        resp.raise_for_status()
        data = resp.json()
        exp_ms = data.get("expiryDate")
        expires_at = datetime.fromtimestamp(float(exp_ms) / 1000.0, tz=timezone.utc) if exp_ms else None
        days_left = max(0, int((expires_at - datetime.now(timezone.utc)).total_seconds() // 86400)) if expires_at else 0
        seats_total = int(data.get("maximumNumberOfUsers", 0))
        seats_used = int((data.get("status") or {}).get("currentNumberOfUsers", 0))
        return LicenceInfo(
            product="Bitbucket Data Center",
            days_left=days_left,
            seats_used=seats_used,
            seats_total=seats_total,
            expires_at=expires_at,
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
        if "mirror" in group.role or "mirror" in group.id:
            resp = http.get(f"{base}/rest/mirroring/1.0/mirrors", headers=headers, auth=auth)
            resp.raise_for_status()
            items = resp.json().get("values", resp.json().get("mirrors", []))
            return [
                Member(
                    name=str(m.get("name") or m.get("id", "mirror")),
                    state="online" if m.get("enabled", True) else "offline",
                )
                for m in items
            ]
        resp = http.get(f"{base}/rest/api/1.0/cluster/nodes", headers=headers, auth=auth)
        resp.raise_for_status()
        return [
            Member(
                name=str(n.get("name") or n.get("id", "node")),
                state="online" if str(n.get("state", "RUNNING")).upper() in ("RUNNING", "ONLINE", "ACTIVE") else "offline",
            )
            for n in resp.json().get("nodes", [])
        ]


register_pack("bitbucket", BitbucketPack())
