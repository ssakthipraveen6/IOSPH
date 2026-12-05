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
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return PackCheck(True, "not_configured", "No Nexus IQ URL configured")
        resp = http.get(f"{base}/ping", headers=headers, auth=auth)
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
            resp = http.get(f"{base}/ping", headers=headers, auth=auth)
            resp.raise_for_status()
            return [Sample({"sentinel_app": app.app}, 1.0, now, "pack_up")]

        return safe_poll(app, base, _do, breakers=breakers)

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        return None

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        return None


register_pack("nexusiq", NexusIqPack())
