from dataclasses import dataclass
from datetime import datetime

from sentinel.predict.baseline import Baseline, _how, score


@dataclass
class AnomalyAlert:
    app: str
    signal: str
    at: datetime
    score: float
    message: str


class AnomalyDetector:
    """Fires an anomaly alert when |robust z| >= 4 for 3 consecutive 5-min windows."""

    def __init__(self) -> None:
        self._streaks: dict[tuple[str, str], int] = {}

    def check(
        self,
        app: str,
        signal: str,
        baseline: Baseline,
        at: datetime,
        value: float,
    ) -> AnomalyAlert | None:
        z = score(baseline, at, value)
        key = (app, signal)
        if abs(z) >= 4.0:
            self._streaks[key] = self._streaks.get(key, 0) + 1
        else:
            self._streaks[key] = 0
            return None

        if self._streaks[key] >= 3:
            med = baseline.median.get(_how(at), 1.0) or 1.0
            mult = value / med
            day_name = at.strftime("%A")
            hm = at.strftime("%H:00")
            return AnomalyAlert(
                app=app,
                signal=signal,
                at=at,
                score=z,
                message=f"{signal} {mult:.1f}x normal for a {day_name} {hm}",
            )
        return None
