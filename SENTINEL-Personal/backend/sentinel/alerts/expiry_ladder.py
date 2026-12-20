"""Expiry ladder helper for certificates, licences, and credentials (Plan 19 Step 10)."""
from __future__ import annotations

DEFAULT_EXPIRY_LADDER: tuple[int, ...] = (90, 60, 30, 15, 7, 1)


def expiry_step_and_severity(
    days_left: int | None,
    ladder: list[int] | tuple[int, ...] | None = None,
) -> tuple[int | None, str | None, bool]:
    """Return ``(threshold_crossed, severity, should_page)`` for ``days_left``.

    - `days_left <= 0`: ``(0, "critical", True)`` (expired)
    - `days_left <= 1`: ``(1, "critical", True)``
    - `days_left <= 7` or `<= 15`: ``(step, "critical", False)``
    - `days_left <= 30`: ``(step, "warning", False)``
    - `days_left <= 60` or `<= 90`: ``(step, "info", False)``
    - Otherwise / `None`: ``(None, None, False)``
    """
    if days_left is None:
        return None, None, False
    steps = sorted(set(int(x) for x in (ladder or DEFAULT_EXPIRY_LADDER) if int(x) > 0))
    if days_left <= 0:
        return 0, "critical", True
    matched = next((s for s in steps if days_left <= s), None)
    if matched is None:
        return None, None, False
    if matched <= 1:
        return matched, "critical", True
    if matched <= 15:
        return matched, "critical", False
    if matched <= 30:
        return matched, "warning", False
    return matched, "info", False
