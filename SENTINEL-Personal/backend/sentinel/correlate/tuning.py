"""Learn from operator verdicts: how often each kind of evidence pointed at the real root.

Every candidate reason the engine writes maps to one weight in correlation.yaml. For the
problems of the last ``days`` days that an operator marked confirmed or rejected, each weight
gets a count of how often its reason was on the chosen root when the verdict was "confirmed"
(right) or "rejected" (wrong). The suggested weight is the current weight scaled by how much
better than average that reason did, rounded and kept between 1 and 20. SENTINEL never
changes correlation.yaml itself; the page shows the YAML to paste.

``calibrated_confidence`` turns the share of confirmed verdicts for problems with the same
number of reasons into the confidence shown on new problems, once there are enough verdicts.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.correlate.engine import ProblemRow
from sentinel.correlate.settings import CorrelationSettings

# Below this many verdicts the suggestions and the calibration are not shown.
MIN_VERDICTS = 20

WEIGHT_NAMES = ("fan_out", "started_first", "servicenow_change", "host_file_change", "vip_vs_local", "shared_suspect")


def reason_weight(reason: str) -> str | None:
    """The correlation.yaml weight behind one candidate reason, or None for a shared rule."""
    r = reason.lower()
    if r == "depends_on":
        return "fan_out"
    if r == "started first":
        return "started_first"
    if r.startswith("change ") and "finished" in r:
        return "servicenow_change"
    if r.startswith("host file change"):
        return "host_file_change"
    if "vip slow" in r:
        return "vip_vs_local"
    if "alerting apps sit on" in r:
        return "shared_suspect"
    return None


@dataclass
class WeightStats:
    name: str
    current: float
    right: int = 0
    wrong: int = 0

    @property
    def total(self) -> int:
        return self.right + self.wrong

    @property
    def share(self) -> float | None:
        return self.right / self.total if self.total else None


def _root_reasons(row: ProblemRow) -> list[str]:
    for c in row.candidates or []:
        if c.get("component_id") == row.root:
            return list(c.get("reasons") or [])
    return []


def verdict_rows(session: Session, now: datetime, days: int = 90, demo: bool = False) -> list[ProblemRow]:
    """Problems with a verdict in the last ``days`` days: only demo-* rows when ``demo``, else none of them."""
    since = now - timedelta(days=days)
    demo_filter = ProblemRow.id.like("demo-%") if demo else ~ProblemRow.id.like("demo-%")
    return list(
        session.scalars(
            select(ProblemRow).where(
                ProblemRow.verdict.in_(("confirmed", "rejected")),
                ProblemRow.started_at >= since,
                demo_filter,
            )
        ).all()
    )


def tuning_report(rows: list[ProblemRow], cfg: CorrelationSettings) -> dict:
    """Per-weight right/wrong counts, suggested weights and the YAML to paste."""
    stats = {n: WeightStats(n, float(getattr(cfg.weights, n))) for n in WEIGHT_NAMES}
    confirmed = sum(1 for r in rows if r.verdict == "confirmed")
    wrong_roots: dict[str, int] = {}
    for row in rows:
        seen: set[str] = set()
        for reason in _root_reasons(row):
            name = reason_weight(reason)
            if name is None or name in seen:
                continue
            seen.add(name)
            if row.verdict == "confirmed":
                stats[name].right += 1
            else:
                stats[name].wrong += 1
        if row.verdict == "rejected" and row.actual_root:
            wrong_roots[row.actual_root] = wrong_roots.get(row.actual_root, 0) + 1

    enough = len(rows) >= MIN_VERDICTS
    avg = confirmed / len(rows) if rows else 0.0
    weights = []
    for st in stats.values():
        suggested = None
        if enough and st.total >= 3 and avg > 0 and st.share is not None:
            suggested = float(max(1, min(20, round(st.current * st.share / avg))))
        weights.append({
            "name": st.name,
            "current": st.current,
            "right": st.right,
            "wrong": st.wrong,
            "share": round(st.share, 3) if st.share is not None else None,
            "suggested": suggested,
        })
    changed = [w for w in weights if w["suggested"] is not None and w["suggested"] != w["current"]]
    yaml_lines = ["weights:"] + [f"  {w['name']}: {w['suggested'] if w['suggested'] is not None else w['current']:g}" for w in weights]
    return {
        "verdicts": len(rows),
        "confirmed": confirmed,
        "rejected": len(rows) - confirmed,
        "min_verdicts": MIN_VERDICTS,
        "enough": enough,
        "accuracy": round(avg, 3) if rows else None,
        "weights": weights,
        "changes_suggested": len(changed),
        "yaml": "\n".join(yaml_lines) + "\n" if changed else None,
        "missed_roots": [
            {"item": k, "times": v} for k, v in sorted(wrong_roots.items(), key=lambda kv: (-kv[1], kv[0]))
        ][:10],
    }


def calibration_table(rows: list[ProblemRow]) -> dict[int, float] | None:
    """Share of confirmed verdicts by number of root reasons (3+ grouped), or None when too few."""
    if len(rows) < MIN_VERDICTS:
        return None
    buckets: dict[int, list[int]] = {}
    for row in rows:
        n = min(3, len(_root_reasons(row)))
        buckets.setdefault(n, []).append(1 if row.verdict == "confirmed" else 0)
    return {n: sum(v) / len(v) for n, v in buckets.items() if len(v) >= 5}


def calibrated_confidence(table: dict[int, float] | None, reasons: int, fallback: float) -> float:
    """Confidence for a problem with ``reasons`` root reasons: the measured share when known."""
    if not table:
        return fallback
    share = table.get(min(3, reasons))
    if share is None:
        return fallback
    return round(min(0.99, max(0.05, share)), 4)
