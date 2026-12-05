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


class PerformanceCenterPack:
    """OpenText / Micro Focus LoadRunner Enterprise (Performance Center) pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id="running_tests", title="Running tests", promql=f'max(pc_running_tests{{sentinel_app="{app.app}"}})', unit="tests"),
            KeySignal(id="load_generators_online_pct", title="Load generators online vs expected", promql=f'100 * sum(sentinel_group_members{{sentinel_app="{app.app}",state="online"}}) / clamp_min(sum(sentinel_group_expected{{sentinel_app="{app.app}"}}), 1)', unit="%", direction="lower_is_worse", warn=90, crit=75),
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"), app)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return PackCheck(True, "not_configured", "No Performance Center URL configured")
        try:
            resp = http.get(f"{base}/LoadTest/rest/health", headers=headers, auth=auth)
            ok = resp.status_code == 200
            return PackCheck(ok, "ok" if ok else "error", f"HTTP {resp.status_code}")
        except httpx.HTTPError as exc:
            return PackCheck(False, "error", str(exc))

    def poll(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str], breakers: BreakerRegistry | None = None) -> list[Sample]:
        base, headers, auth = resolve_url_and_auth(app, get_secret)

        def _do() -> list[Sample]:
            now = datetime.now(timezone.utc)
            resp = http.get(f"{base}/LoadTest/rest/health", headers=headers, auth=auth)
            resp.raise_for_status()
            return [Sample({"sentinel_app": app.app}, 1.0, now, "pack_up")]

        return safe_poll(app, base, _do, breakers=breakers)

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        return None

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        return None

    def group_members(self, app: AppFile, group: NodeGroup, http: httpx.Client, get_secret: Callable[[str], str]) -> list[Member] | None:
        return None


register_pack("performancecenter", PerformanceCenterPack())
