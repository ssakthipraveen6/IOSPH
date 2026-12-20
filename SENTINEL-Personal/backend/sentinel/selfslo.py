"""SENTINEL's own service levels (final plan E5): measured values only, never made up.

Each entry has ``value`` (None when it cannot be measured), ``target`` from
``SENTINEL_SELF_SLO_TARGETS`` (None shows "target not set") and ``status``:
``healthy`` (meets target), ``warning`` (misses it), ``no_target`` or ``unknown``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from sentinel.stores.metrics import StoreUnavailable


@dataclass(frozen=True)
class SelfSlo:
    id: str
    title: str
    unit: str
    higher_is_better: bool
    query: str | None = None  # instant MetricsQL; None = computed another way


SLOS: list[SelfSlo] = [
    SelfSlo(
        "api_availability", "API availability (30 days, share of requests without a server error)", "%", True,
        "100 * (1 - (sum(increase(sentinel_api_errors_total[30d])) or vector(0))"
        " / sum(increase(sentinel_api_requests_total[30d])))",
    ),
    SelfSlo(
        "api_p95_ms", "API response time, slowest route (95th percentile of 1-minute averages, 24 h)", "ms", False,
        "max(quantile_over_time(0.95, sentinel_api_request_duration_ms[1d]))",
    ),
    SelfSlo("assets_reporting_pct", "Expected signals that have data", "%", True),
    SelfSlo("alert_eval_lag_s", "Time since the alert rules last ran", "s", False,
            'max(sentinel_job_last_run_seconds{job="alerts"})'),
    SelfSlo("backup_ok_pct", "Backups that are fresh", "%", True, "100 * avg(last_over_time(backup_ok[2h]))"),
    SelfSlo("audit_chain_ok", "Audit hash chain intact (1 = yes)", "", True,
            "min(last_over_time(sentinel_audit_chain_ok[2d]))"),
    SelfSlo("vm_copy_gap_pct", "Series count difference between the VictoriaMetrics copies", "%", False),
    SelfSlo("ingest_delay_s", "Log ingest delay", "s", False),
    SelfSlo("notification_latency_s", "Alert e-mail delay", "s", False),
]

NOT_MEASURED = {
    "ingest_delay_s": "not measured: the log table has no arrival-time column to query yet (each line shows its own delay in Logs)",
    "notification_latency_s": "not measured yet",
}


def _status(value: float | None, target: float | None, higher: bool) -> str:
    if value is None:
        return "unknown"
    if target is None:
        return "no_target"
    ok = value >= target if higher else value <= target
    return "healthy" if ok else "warning"


def _target(targets: dict[str, Any], slo_id: str) -> float | None:
    raw = (targets or {}).get(slo_id)
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None  # a FILL- placeholder or a typo is "target not set"


def vm_copy_gap(node_series: dict[str, int | None]) -> tuple[float | None, str | None]:
    """Percent difference of total series between the VictoriaMetrics nodes."""
    if len(node_series) < 2:
        return None, "only one VictoriaMetrics node is configured"
    down = [u for u, n in node_series.items() if n is None]
    if down:
        return None, f"could not read series count from {', '.join(down)}"
    counts = [int(n or 0) for n in node_series.values()]
    top = max(counts)
    if top == 0:
        return None, "no series stored yet"
    return round(100.0 * (top - min(counts)) / top, 2), None


def compute(
    query: Callable[[str], list[Any]],
    targets: dict[str, Any],
    now_ts: float,
    coverage_summary: dict[str, int] | None,
    node_series: dict[str, int | None],
    answers: dict[str, Any] | None = None,
) -> list[dict]:
    """Build the SLO list. ``answers`` maps SLO id to an already-run query result (or
    StoreUnavailable); missing ones are asked through ``query``."""
    out = []
    for slo in SLOS:
        value: float | None = None
        reason: str | None = None
        if slo.id in NOT_MEASURED:
            reason = NOT_MEASURED[slo.id]
        elif slo.id == "assets_reporting_pct":
            if coverage_summary is None:
                reason = "metrics store not reachable"
            else:
                total = sum(coverage_summary.values())
                if total:
                    value = round(100.0 * coverage_summary.get("ok", 0) / total, 1)
                else:
                    reason = "no signals expected yet"
        elif slo.id == "vm_copy_gap_pct":
            value, reason = vm_copy_gap(node_series)
        else:
            res = (answers or {}).get(slo.id)
            if res is None:
                try:
                    res = query(slo.query or "")
                except StoreUnavailable as exc:
                    res = exc
            if isinstance(res, StoreUnavailable):
                reason = "metrics store not reachable"
            elif not res:
                reason = "no data yet"
            else:
                v = float(res[0].value)
                if v != v:  # NaN (for example no requests in the window)
                    reason = "no data yet"
                elif slo.id == "alert_eval_lag_s":
                    value = round(max(0.0, now_ts - v), 0)
                else:
                    value = round(v, 3)
        target = _target(targets, slo.id)
        status = _status(value, target, slo.higher_is_better)
        if status == "no_target" and reason is None:
            reason = "target not set (SENTINEL_SELF_SLO_TARGETS)"
        out.append({
            "id": slo.id,
            "title": slo.title,
            "unit": slo.unit,
            "value": value,
            "target": target,
            "higher_is_better": slo.higher_is_better,
            "status": status,
            "reason": reason,
        })
    return out
