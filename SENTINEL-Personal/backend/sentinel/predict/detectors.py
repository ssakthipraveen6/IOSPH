"""Pure anomaly detectors for spikes, cold starts, slow creeps, shifts, silence, and signal agreement."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

import numpy as np

from sentinel.predict.baseline import Baseline, _how, change_points, score


@dataclass(frozen=True)
class Finding:
    detector: Literal["spike", "cold_start", "creep", "shift", "silence", "ratio"]
    score: float
    at: datetime
    message: str


def _matches_bad(z_val: float, threshold: float, bad: str) -> bool:
    if bad == "up":
        return z_val >= threshold
    if bad == "down":
        return z_val <= -threshold
    return abs(z_val) >= threshold


def spike(
    baseline: Baseline,
    points: list[tuple[datetime, float]],
    z: float = 4.0,
    windows: int = 3,
    bad: str = "up",
) -> Finding | None:
    if len(points) < windows or windows < 1:
        return None
    tail = points[-windows:]
    scores = [score(baseline, at, val) for at, val in tail]
    if not all(_matches_bad(s, z, bad) for s in scores):
        return None
    at, val = tail[-1]
    med = baseline.median.get(_how(at), 1.0) or 1.0
    mult = val / med if med else 0.0
    return Finding(
        detector="spike",
        score=round(abs(scores[-1]), 2),
        at=at,
        message=f"{mult:.1f}x normal for {at.strftime('%A %H:00')}",
    )


def cold_start(
    history_24h: list[tuple[datetime, float]],
    points: list[tuple[datetime, float]],
    z: float = 5.0,
    windows: int = 3,
    bad: str = "up",
) -> Finding | None:
    if len(history_24h) < 6 or len(points) < windows or windows < 1:
        return None
    vals = np.array([v for _, v in history_24h], dtype=float)
    med = float(np.median(vals))
    mad = float(np.median(np.abs(vals - med)))
    scale = max(1.4826 * mad, abs(med) * 0.05, 1e-6)
    tail = points[-windows:]
    scores = [(val - med) / scale for _, val in tail]
    if not all(_matches_bad(s, z, bad) for s in scores):
        return None
    at, val = tail[-1]
    return Finding(
        detector="cold_start",
        score=round(abs(scores[-1]), 2),
        at=at,
        message=f"Cold-start {abs(scores[-1]):.1f}σ from 24h median ({val:.2f} vs {med:.2f})",
    )


def creep(
    points_28d: list[tuple[datetime, float]],
    pct_per_day: float = 5.0,
    min_days: int = 7,
    bad: str = "up",
) -> Finding | None:
    if len(points_28d) < 4:
        return None
    pts = sorted(points_28d, key=lambda p: p[0])
    t0 = pts[0][0]
    span_days = (pts[-1][0] - t0).total_seconds() / 86400.0
    if span_days < float(min_days):
        return None

    xs = np.array([(t - t0).total_seconds() / 86400.0 for t, _ in pts], dtype=float)
    ys = np.array([v for _, v in pts], dtype=float)

    # Subsample to at most 120 points so pairwise Theil-Sen stays O(1) fast.
    if len(xs) > 120:
        idx = np.linspace(0, len(xs) - 1, 120, dtype=int)
        xs = xs[idx]
        ys = ys[idx]

    slopes: list[float] = []
    n = len(xs)
    for i in range(n - 1):
        dx = xs[i + 1 :] - xs[i]
        mask = dx > 1e-6
        if np.any(mask):
            slopes.extend(((ys[i + 1 :][mask] - ys[i]) / dx[mask]).tolist())
    if not slopes:
        return None
    slope_day = float(np.median(np.array(slopes, dtype=float)))
    ref = max(abs(float(np.median(ys))), 1e-6)
    pct = (slope_day / ref) * 100.0

    if bad == "up" and pct < pct_per_day:
        return None
    if bad == "down" and pct > -pct_per_day:
        return None
    if bad == "both" and abs(pct) < pct_per_day:
        return None

    return Finding(
        detector="creep",
        score=round(abs(pct), 2),
        at=pts[-1][0],
        message=f"Creeping at {pct:+.1f}%/day over {span_days:.0f}d",
    )


def shift(points_1d: list[tuple[datetime, float]], bad: str = "up") -> Finding | None:
    if len(points_1d) < 12:
        return None
    hits = change_points(points_1d)
    if not hits:
        return None
    at = hits[-1]
    before = [v for t, v in points_1d if t < at]
    after = [v for t, v in points_1d if t >= at]
    if not before or not after:
        return None
    med_b = float(np.median(np.array(before, dtype=float)))
    med_a = float(np.median(np.array(after, dtype=float)))
    mad_b = float(np.median(np.abs(np.array(before, dtype=float) - med_b)))
    delta_z = (med_a - med_b) / max(1.4826 * mad_b, abs(med_b) * 0.05, 1e-6)
    if not _matches_bad(delta_z, 0.1, bad):
        return None
    return Finding(
        detector="shift",
        score=round(abs(delta_z), 2),
        at=at,
        message=f"Step shift ({delta_z:+.1f}σ) at {at.strftime('%H:%M')}",
    )


def silence(
    volume_points: list[tuple[datetime, float]],
    baseline_level: float,
    pct: float = 20.0,
    minutes: int = 15,
) -> Finding | None:
    if baseline_level <= 0 or len(volume_points) < 2:
        return None
    pts = sorted(volume_points, key=lambda p: p[0])
    latest_t = pts[-1][0]
    cutoff = latest_t - timedelta(minutes=minutes)
    recent = [p for p in pts if p[0] >= cutoff]
    if len(recent) < 2:
        return None
    threshold = baseline_level * (pct / 100.0)
    if all(v <= threshold for _, v in recent):
        avg_v = sum(v for _, v in recent) / len(recent)
        ratio = (avg_v / baseline_level) * 100.0
        return Finding(
            detector="silence",
            score=round(max(1.0, 100.0 - ratio), 2),
            at=latest_t,
            message=f"Volume dropped to {ratio:.0f}% of baseline for {minutes}m",
        )
    return None


def agreement(
    findings_by_entity: dict[str, list[tuple[str, Finding]]],
    minutes: int = 10,
    min_signals: int = 2,
) -> dict[str, int]:
    """Count distinct signals with findings within ``minutes`` of each entity's latest finding."""
    out: dict[str, int] = {}
    win = timedelta(minutes=minutes)
    for entity, items in findings_by_entity.items():
        if not items:
            continue
        latest = max(f.at for _, f in items)
        distinct = {sig for sig, f in items if latest - f.at <= win}
        if len(distinct) >= min_signals:
            out[entity] = len(distinct)
    return out
