from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
import numpy as np


class NotEnoughHistory(ValueError):
    """Raised when fewer than 14 days of history are available."""


@dataclass
class Baseline:
    """Hour-of-week median and MAD baseline (168 buckets)."""

    median: dict[int, float]
    mad: dict[int, float]


def _how(dt: datetime) -> int:
    return dt.weekday() * 24 + dt.hour


def fit_baseline(points: list[tuple[datetime, float]]) -> Baseline:
    if len(points) < 2:
        raise NotEnoughHistory("Need at least 14 days of data")
    span_days = (max(p[0] for p in points) - min(p[0] for p in points)).total_seconds() / 86400.0
    if span_days < 14.0:
        raise NotEnoughHistory("Need at least 14 days of data")

    buckets: dict[int, list[float]] = defaultdict(list)
    for dt, val in points:
        buckets[_how(dt)].append(val)

    med: dict[int, float] = {}
    mad: dict[int, float] = {}
    for h in range(168):
        vals = buckets.get(h) or [p[1] for p in points]
        arr = np.array(vals, dtype=float)
        m = float(np.median(arr))
        d = float(np.median(np.abs(arr - m)))
        med[h] = m
        mad[h] = max(d, abs(m) * 0.01, 1e-6)

    return Baseline(median=med, mad=mad)


def score(baseline: Baseline, at: datetime, value: float) -> float:
    """Compute robust z-score against the hour-of-week baseline."""
    h = _how(at)
    m = baseline.median.get(h, 0.0)
    d = max(baseline.mad.get(h, 1e-6), abs(m) * 0.01, 1e-6)
    return (value - m) / (1.4826 * d)


def change_points(
    points: list[tuple[datetime, float]],
    threshold: float = 5.0,
    drift: float = 0.5,
) -> list[datetime]:
    """Detect step shifts using two-sided CUSUM over normalized series."""
    if len(points) < 6:
        return []
    vals = np.array([p[1] for p in points], dtype=float)
    init = vals[: max(3, len(vals) // 4)]
    mean = float(np.mean(init))
    std = max(float(np.std(init)), abs(mean) * 0.02, 1.0)

    s_pos = 0.0
    s_neg = 0.0
    detected: list[datetime] = []
    for dt, v in points:
        z = (v - mean) / std
        s_pos = max(0.0, s_pos + z - drift)
        s_neg = max(0.0, s_neg - z - drift)
        if s_pos > threshold or s_neg > threshold:
            detected.append(dt)
            s_pos = 0.0
            s_neg = 0.0
    return detected
