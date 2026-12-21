from dataclasses import dataclass
from typing import Literal


@dataclass
class SLO:
    app: str
    objective: float
    window_days: int = 30
    signal: Literal["availability", "journey"] = "availability"


def burn(
    slo: SLO,
    downtime_min: float = 0.0,
    error_rate_1h: float = 0.0,
    error_rate_6h: float = 0.0,
    disabled_min: float = 0.0,
) -> dict:
    """Compute SLO error budget remaining and fast/slow burn rates, excluding disabled time."""
    total_min = slo.window_days * 1440.0
    active_min = max(1.0, total_min - max(0.0, disabled_min))
    error_budget_fraction = max(1e-6, (100.0 - slo.objective) / 100.0)
    budget_min = active_min * error_budget_fraction
    budget_left_pct = max(0.0, ((budget_min - downtime_min) / budget_min) * 100.0)

    burn_1h = round(error_rate_1h / error_budget_fraction, 2)
    burn_6h = round(error_rate_6h / error_budget_fraction, 2)
    sli = round(100.0 - (downtime_min / active_min) * 100.0, 4)

    return {
        "sli": sli,
        "budget_left_pct": round(budget_left_pct, 2),
        "burn_rate_1h": burn_1h,
        "burn_rate_6h": burn_6h,
        "fast_alert": burn_1h > 14.4,
        "slow_alert": burn_6h > 6.0,
        "disabled_hours": round(max(0.0, disabled_min) / 60.0, 2),
    }
