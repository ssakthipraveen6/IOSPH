from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal


@dataclass
class Forecast:
    hits_limit_at: datetime | None
    slope_per_day: float
    confidence: Literal["low", "medium", "high"]


def slope_per_day(points: list[tuple[datetime, float]]) -> float:
    """Least-squares slope of (time, value) points, in value units per day.

    Returns 0.0 with fewer than two points or when all points share one time.
    Shared by the capacity, hosts, Avi/NAS and forecast code.
    """
    if len(points) < 2:
        return 0.0
    t0 = points[0][0].timestamp()
    xs = [(p[0].timestamp() - t0) / 86400.0 for p in points]
    ys = [p[1] for p in points]
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    denom = sum((x - mx) ** 2 for x in xs)
    if denom == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom


def forecast(
    points: list[tuple[datetime, float]],
    horizon_days: int,
    limit: float,
) -> Forecast:
    """Linear trend forecast with confidence based on history span."""
    if len(points) < 2:
        return Forecast(hits_limit_at=None, slope_per_day=0.0, confidence="low")

    span_days = (points[-1][0] - points[0][0]).total_seconds() / 86400.0
    confidence: Literal["low", "medium", "high"] = (
        "low" if span_days < 3.0 else "high" if span_days >= 14.0 else "medium"
    )

    slope = slope_per_day(points)
    last_t, last_val = points[-1]
    if last_val >= limit:
        # Already at the limit, whatever the trend.
        return Forecast(hits_limit_at=last_t, slope_per_day=slope, confidence=confidence)
    if slope <= 0:
        return Forecast(hits_limit_at=None, slope_per_day=slope, confidence=confidence)

    days_left = (limit - last_val) / slope
    if days_left > horizon_days:
        return Forecast(hits_limit_at=None, slope_per_day=slope, confidence=confidence)

    return Forecast(
        hits_limit_at=last_t + timedelta(days=days_left),
        slope_per_day=slope,
        confidence=confidence,
    )


def days_until_limit(
    points: list[tuple[datetime, float]],
    limit: float = 100.0,
    min_span_hours: float = 0.0,
    min_slope: float = 0.01,
) -> float | None:
    """Days until the trend of (time, percent) points reaches ``limit``.

    Returns None when there are too few points, the history is shorter than
    ``min_span_hours``, or usage is flat or falling. Returns 0.0 when the
    limit is already reached. Used by the Avi/NAS page for NAS shares.
    """
    if len(points) < 2:
        return None
    pts = sorted(points, key=lambda p: p[0])
    if (pts[-1][0] - pts[0][0]).total_seconds() / 3600.0 < min_span_hours:
        return None
    current = pts[-1][1]
    if current >= limit:
        return 0.0
    slope = slope_per_day(pts)
    if slope <= min_slope:
        return None
    return round((limit - current) / slope, 1)
