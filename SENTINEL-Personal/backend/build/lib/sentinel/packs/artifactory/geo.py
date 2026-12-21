"""Artifactory replication lag per target site.

Artifactory reports, for each replicated repository, the targets it pushes to
and when each last completed (GET /artifactory/api/replication/{repoKey}).
The lag is the time since that last completed sync.
"""
from datetime import datetime, timezone
from urllib.parse import urlparse
from sentinel.timeutil import parse_time as _parse_time


def replication_lag(payload: dict, now: datetime | None = None) -> list[dict]:
    """Extract per-site replication lag and status.

    Each target may give ``lag_seconds`` directly, or ``lastCompleted`` from
    which the lag is worked out. The site is ``site`` when given, else the host
    of the target ``url``.
    """
    now = now or datetime.now(timezone.utc)
    out: list[dict] = []
    for t in payload.get("targets", []):
        site = t.get("site") or urlparse(str(t.get("url", ""))).hostname or "unknown"
        if "lag_seconds" in t:
            lag = float(t.get("lag_seconds") or 0.0)
        else:
            done = _parse_time(t.get("lastCompleted"))
            lag = max(0.0, (now - done).total_seconds()) if done else None
        out.append({"site": site, "lag_seconds": lag, "status": str(t.get("status", "unknown"))})
    return out
