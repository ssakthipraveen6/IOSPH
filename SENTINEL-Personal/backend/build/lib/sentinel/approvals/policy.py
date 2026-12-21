from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo


_REGION_TZ = {
    "emea": "Europe/London",
    "apac": "Asia/Kolkata",
    "amer": "America/New_York",
}


def is_business_hours(now: datetime, owner_region: str, settings: dict[str, Any]) -> bool:
    """Return True if local time in owner_region is Mon-Fri 08:00-19:00 (or configured)."""
    tz = ZoneInfo(_REGION_TZ.get(owner_region, owner_region or "UTC"))
    local = now.astimezone(tz)
    if local.weekday() >= 5:
        return False
    bh = settings.get("business_hours", {})
    start_h = int(bh.get("start_hour", 8))
    end_h = int(bh.get("end_hour", 19))
    return start_h <= local.hour < end_h


def required_approvals(
    req: Any,
    now: datetime,
    owner_region: str = "UTC",
    settings: dict[str, Any] | None = None,
) -> list[Literal["operator", "manager"]]:
    """Determine required approval roles for an incident or fix_action request."""
    cfg = settings or {}
    if req.kind == "incident":
        if req.priority is not None and req.priority <= 2:
            return ["operator", "manager"]
        return ["operator"]

    if req.kind == "fix_action":
        if req.risk == "normal":
            if is_business_hours(now, owner_region, cfg):
                return ["operator", "manager"]
            return ["operator"]
        return ["operator"]

    return ["operator"]
