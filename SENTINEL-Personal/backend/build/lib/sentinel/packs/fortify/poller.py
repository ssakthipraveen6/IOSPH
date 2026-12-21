from collections.abc import Callable
from datetime import datetime, timedelta, timezone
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


def _parse_iso(ts: object) -> datetime | None:
    if not isinstance(ts, str) or not ts.strip():
        return None
    try:
        dt = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class FortifyPack:
    """Fortify Software Security Center app pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id="scan_queue", title="Scan queue", promql=f'max(fortify_scan_queue_length{{sentinel_app="{app.app}"}})', unit="jobs", warn=20, crit=50),
            KeySignal(id="sensors_online_pct", title="Sensors online vs expected", promql=f'100 * sum(sentinel_group_members{{sentinel_app="{app.app}",state="online"}}) / clamp_min(sum(sentinel_group_expected{{sentinel_app="{app.app}"}}), 1)', unit="%", direction="lower_is_worse", warn=90, crit=75),
            KeySignal(id="scan_duration_p95", title="Scan duration p95", promql=f'avg(fortify_scan_duration_seconds{{sentinel_app="{app.app}"}})', unit="s", warn=600, crit=1800),
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"), app)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        return http_check(app, http, get_secret, "/ssc/api/v1/cloud/system/health", "No Fortify SSC URL configured")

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
            cutoff_1h = now - timedelta(hours=1)
            resp = http.get(f"{base}/ssc/api/v1/cloud/system/health", headers=headers, auth=auth)
            resp.raise_for_status()
            out = [Sample({"sentinel_app": app.app}, 1.0, now, "pack_up")]
            try:
                wr = http.get(f"{base}/ssc/api/v1/cloud/workers", headers=headers, auth=auth)
                if wr.status_code == 200:
                    for w in wr.json().get("data") or []:
                        sname = str(w.get("name") or w.get("uuid") or "sensor")
                        up = 1.0 if str(w.get("state", "")).upper() in ("ACTIVE", "ONLINE", "IDLE", "BUSY") else 0.0
                        out.append(Sample({"sentinel_app": app.app, "sensor": sname}, up, now, "fortify_sensor_up"))
                        seen = _parse_iso(w.get("lastSeen") or w.get("last_seen"))
                        if seen:
                            out.append(
                                Sample(
                                    {"sentinel_app": app.app, "sensor": sname},
                                    max(0.0, (now - seen).total_seconds()),
                                    now,
                                    "fortify_sensor_last_seen_seconds",
                                )
                            )
            except (httpx.HTTPError, ValueError):
                pass
            try:
                jr = http.get(f"{base}/ssc/api/v1/cloud/jobs", headers=headers, auth=auth)
                if jr.status_code == 200:
                    queued = running = failed_1h = 0
                    for j in jr.json().get("data") or []:
                        st = str(j.get("state") or j.get("status") or "").upper()
                        if st in ("PENDING", "QUEUED"):
                            queued += 1
                        elif st == "RUNNING":
                            running += 1
                        elif st in ("FAILED", "ERROR"):
                            fin = _parse_iso(j.get("finishedAt") or j.get("completedAt"))
                            if fin is None or fin >= cutoff_1h:
                                failed_1h += 1
                    out.extend([
                        Sample({"sentinel_app": app.app, "state": "queued"}, float(queued), now, "fortify_scan_jobs"),
                        Sample({"sentinel_app": app.app, "state": "running"}, float(running), now, "fortify_scan_jobs"),
                        Sample({"sentinel_app": app.app, "state": "failed_1h"}, float(failed_1h), now, "fortify_scan_jobs"),
                    ])
            except (httpx.HTTPError, ValueError):
                pass
            return out

        return safe_poll(app, base, _do, breakers=breakers)

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        try:
            resp = http.get(f"{base}/ssc/api/v1/cloud/system/version", headers=headers, auth=auth)
            if resp.status_code != 200:
                return None
            ver = resp.json().get("version")
            return {"fortify": str(ver)} if ver else None
        except (httpx.HTTPError, ValueError):
            return None

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        return None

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
        resp = http.get(f"{base}/ssc/api/v1/cloud/workers", headers=headers, auth=auth)
        resp.raise_for_status()
        return [
            Member(
                name=str(w.get("name") or w.get("uuid", "sensor")),
                state="online" if str(w.get("state", "")).upper() in ("ACTIVE", "ONLINE", "IDLE", "BUSY") else "offline",
            )
            for w in resp.json().get("data", [])
        ]


register_pack("fortify", FortifyPack())
