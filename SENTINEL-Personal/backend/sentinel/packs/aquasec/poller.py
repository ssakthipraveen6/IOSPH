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
    http_check,
    load_log_patterns_yaml,
    load_rules_yaml,
    register_pack,
    resolve_url_and_auth,
    safe_poll,
)
from sentinel.stores.metrics import Sample


class AquaSecPack:
    """Aqua Security Enterprise app pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id="scan_queue", title="Scan queue", promql=f'max(aquasec_scan_queue{{sentinel_app="{app.app}"}})', unit="items", warn=50, crit=200),
            KeySignal(id="failed_scans", title="Failed scans", promql=f'max(aquasec_failed_scans{{sentinel_app="{app.app}"}})', unit="items", warn=5, crit=20),
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"), app)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        return http_check(app, http, get_secret, "/api/v1/health", "No Aqua URL configured")

    def poll(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str], breakers: BreakerRegistry | None = None) -> list[Sample]:
        base, headers, auth = resolve_url_and_auth(app, get_secret)

        def _do() -> list[Sample]:
            now = datetime.now(timezone.utc)
            resp = http.get(f"{base}/api/v2/scanqueue/summary", headers=headers, auth=auth)
            resp.raise_for_status()
            data = resp.json() if resp.content else {}
            q = float(data.get("count", 0))
            failed = float(data.get("failed", data.get("errors", 0)))
            return [
                Sample({"sentinel_app": app.app}, 1.0, now, "pack_up"),
                Sample({"sentinel_app": app.app}, q, now, "aquasec_scan_queue"),
                Sample({"sentinel_app": app.app}, failed, now, "aquasec_failed_scans"),
            ]

        return safe_poll(app, base, _do, breakers=breakers)

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/api/v1/version", headers=headers, auth=auth)
        if resp.status_code != 200:
            return None
        ver = resp.json().get("version")
        return {"aquasec": str(ver)} if ver else None

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        try:
            resp = http.get(f"{base}/api/v1/settings/license", headers=headers, auth=auth)
            if resp.status_code != 200:
                return None
            data = resp.json()
        except (httpx.HTTPError, ValueError):
            return None
        raw_exp = data.get("expiration_date") or data.get("expiry_date") or data.get("expires_at")
        if not isinstance(raw_exp, str) or not raw_exp.strip():
            return None
        try:
            exp = datetime.fromisoformat(raw_exp.strip().replace("Z", "+00:00"))
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
        days_left = int((exp - datetime.now(timezone.utc)).total_seconds() // 86400)
        return LicenceInfo(
            product="Aqua Security",
            days_left=days_left,
            seats_used=int(data.get("images_scanned") or data.get("used") or 0),
            seats_total=int(data.get("images_limit") or data.get("limit") or 0),
            expires_at=exp,
            source="api",
        )

    def group_members(self, app: AppFile, group: NodeGroup, http: httpx.Client, get_secret: Callable[[str], str]) -> list[Member] | None:
        return None


register_pack("aquasec", AquaSecPack())
