"""Shared UTC ISO formatting and timestamp parsing helpers."""
from __future__ import annotations

from datetime import datetime, timezone
import re


def iso_utc(dt: datetime | float | int | None) -> str | None:
    """Format a datetime or Unix epoch seconds as a UTC ISO-8601 string ending in ``Z``."""
    if dt is None:
        return None
    if isinstance(dt, (int, float)):
        d = datetime.fromtimestamp(float(dt), tz=timezone.utc)
    else:
        d = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_time(raw: object) -> datetime | None:
    """Parse an ISO-8601 string or datetime into a timezone-aware datetime (naive = UTC).

    Accepts ``Z`` and Jira's ``+0000`` style offsets. Empty or unparsable values give None."""
    if not raw:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", str(raw).replace("Z", "+00:00"))
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# Formats seen in vendor licence APIs, e.g. Artifactory's validThrough "Jun 18, 2027".
_DATE_FORMATS = ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%b %d %Y", "%Y-%m-%d", "%d.%m.%Y", "%m/%d/%Y", "%Y/%m/%d")


def parse_date_lenient(raw: object) -> datetime | None:
    """ISO-8601 first, then common written-out dates; timezone-aware (UTC). None when unparsable."""
    dt = parse_time(raw)
    if dt is not None:
        return dt
    text = str(raw or "").strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None
