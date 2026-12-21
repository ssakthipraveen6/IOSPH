"""Node group health evaluation."""
from dataclasses import dataclass
from typing import Literal

GroupStatus = Literal["healthy", "warning", "critical", "no_data", "error", "not_configured", "disabled"]


@dataclass
class GroupHealth:
    """Health summary for a single node group."""

    status: GroupStatus
    expected: int
    online: int | None
    reason: str | None = None
    note: str | None = None


def evaluate_group_health(
    expected: int,
    online: int | None,
    warn_below_pct: int = 90,
    crit_below_pct: int = 75,
    error: str | None = None,
) -> GroupHealth:
    """Compare discovered online count against expected_count."""
    if error:
        return GroupHealth(status="error", expected=expected, online=None, reason=error)
    if online is None:
        return GroupHealth(status="no_data", expected=expected, online=None, reason="No discovery result")
    if expected <= 0:
        return GroupHealth(status="healthy", expected=expected, online=online)

    pct = (online / expected) * 100.0
    if pct < crit_below_pct:
        return GroupHealth(
            status="critical",
            expected=expected,
            online=online,
            reason=f"{online}/{expected} online ({pct:.0f}% < {crit_below_pct}%)",
        )
    if pct < warn_below_pct:
        return GroupHealth(
            status="warning",
            expected=expected,
            online=online,
            reason=f"{online}/{expected} online ({pct:.0f}% < {warn_below_pct}%)",
        )
    if online > expected:
        return GroupHealth(
            status="healthy",
            expected=expected,
            online=online,
            note="above expected: update the YAML",
        )
    return GroupHealth(status="healthy", expected=expected, online=online)
