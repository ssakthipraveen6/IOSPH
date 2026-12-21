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
from sentinel.timeutil import parse_date_lenient


class SonarQubePack:
    """SonarQube app pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id="ce_queue", title="Compute Engine queue", promql=f'max(sonarqube_ce_queue_length{{sentinel_app="{app.app}"}})', unit="tasks", warn=50, crit=200),
            KeySignal(id="analysis_time_p95", title="Analysis time p95", promql=f'avg(sonarqube_ce_task_duration_ms{{sentinel_app="{app.app}"}})', unit="ms", warn=60000, crit=180000),
            KeySignal(id="es_health", title="ES health", promql=f'min(sonarqube_es_green{{sentinel_app="{app.app}"}})', unit="", direction="lower_is_worse", warn=1, crit=1),
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"), app)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return PackCheck(True, "not_configured", "No SonarQube URL configured")
        resp = http.get(f"{base}/api/system/status", headers=headers, auth=auth)
        st = resp.json().get("status") if resp.status_code == 200 else None
        ok = resp.status_code == 200 and st == "UP"
        return PackCheck(ok, "ok" if ok else "error", f"status={st or resp.status_code}")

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
            resp = http.get(f"{base}/api/ce/activity_status", headers=headers, auth=auth)
            resp.raise_for_status()
            d = resp.json()
            labels = {"sentinel_app": app.app}
            return [
                Sample(dict(labels), 1.0, now, "pack_up"),
                Sample(dict(labels), float(d.get("pending", 0)), now, "sonarqube_ce_queue"),
                Sample(dict(labels), float(d.get("inProgress", 0)), now, "sonarqube_ce_in_progress"),
                Sample(dict(labels), float(d.get("failing", 0)), now, "sonarqube_ce_failures"),
                Sample(dict(labels), float(d.get("pendingTime", 0)), now, "sonarqube_ce_pending_ms"),
            ]

        return safe_poll(app, base, _do, breakers=breakers)

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/api/system/status", headers=headers, auth=auth)
        resp.raise_for_status()
        ver = resp.json().get("version")
        return {"sonarqube": str(ver)} if ver else None

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/api/editions/show_license", headers=headers, auth=auth)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        d = resp.json()
        exp = d.get("expiresAt")
        # SonarQube sends a bare date ("2027-03-06"): read it as UTC, not as a naive time.
        expires_at = parse_date_lenient(exp) if exp else None
        days_left = max(0, int((expires_at - datetime.now(timezone.utc)).total_seconds() // 86400)) if expires_at else 0
        return LicenceInfo(
            product="SonarQube",
            days_left=days_left,
            seats_used=int(d.get("loc", 0)),
            seats_total=int(d.get("maxLoc", 0)),
            expires_at=expires_at,
            source="api",
        )


register_pack("sonarqube", SonarQubePack())
