from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
import httpx

from sentinel.alerts.rules import AlertRule
from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.inventory.models import AppFile
from sentinel.packs.base import (
    KeySignal,
    LicenceInfo,
    LogPattern,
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


class GitHubPack:
    """GitHub Enterprise Server app pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id="api_latency", title="API latency", promql=f'avg(github_api_latency_ms{{sentinel_app="{app.app}"}})', unit="ms", warn=500, crit=1500),
            KeySignal(id="actions_queue", title="Actions queue", promql=f'max(github_actions_queue_length{{sentinel_app="{app.app}"}})', unit="jobs", warn=50, crit=200),
            KeySignal(id="replication_health", title="Replication health", promql=f'min(github_replication_ok{{sentinel_app="{app.app}"}})', unit="", direction="lower_is_worse", warn=1, crit=1),
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"), app)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return PackCheck(True, "not_configured", "No GitHub URL configured")
        resp = http.get(f"{base}/api/v3/meta", headers=headers, auth=auth)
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
            resp = http.get(f"{base}/api/v3/enterprise/stats/all", headers=headers, auth=auth)
            resp.raise_for_status()
            d = resp.json()
            labels = {"sentinel_app": app.app}
            repos = float((d.get("repos") or {}).get("total_repos", 0))
            users = float((d.get("users") or {}).get("total_users", 0))
            return [
                Sample(dict(labels), 1.0, now, "pack_up"),
                Sample(dict(labels), repos, now, "github_repos_total"),
                Sample(dict(labels), users, now, "github_users_total"),
            ]

        return safe_poll(app, base, _do, breakers=breakers)

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/api/v3/meta", headers=headers, auth=auth)
        resp.raise_for_status()
        ver = resp.json().get("installed_version")
        return {"github": str(ver)} if ver else None

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/api/v3/enterprise/settings/license", headers=headers, auth=auth)
        resp.raise_for_status()
        d = resp.json()
        return LicenceInfo(
            product="GitHub Enterprise Server",
            days_left=int(d.get("days_until_expiration", 0)),
            seats_used=int(d.get("seats_used", 0)),
            seats_total=int(d.get("seats", 0)),
            source="api",
        )


register_pack("github", GitHubPack())
