from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request

from sentinel.api.cache import cached_view
from sentinel.envscope import request_scope, scoped_range
from sentinel.forecast import forecast
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.stores.fanout import gather
from sentinel.stores.metrics import MetricsClient, Sample, StoreUnavailable

router = APIRouter(prefix="/api/capacity", tags=["capacity"])


def order_capacity_items(items: list[dict]) -> list[dict]:
    """Order capacity forecast items by soonest hits_limit_at, with None last."""
    far = datetime.max.replace(tzinfo=timezone.utc)
    def _key(x: dict) -> datetime:
        v = x.get("hits_limit_at")
        if v is None:
            return far
        if isinstance(v, datetime):
            return v
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return sorted(items, key=_key)


def _forecast_series(metric: str, key: tuple[str, str], samples: list[Sample], horizon_days: int) -> dict | None:
    if len(samples) < 2:
        return None
    pts = sorted(samples, key=lambda s: s.at)
    # Look three horizons ahead so the table also lists what fills up just after it.
    fc = forecast([(p.at, p.value) for p in pts], horizon_days=horizon_days * 3, limit=100.0)
    hits_limit_at = fc.hits_limit_at if fc.slope_per_day > 0.01 or pts[-1].value >= 100.0 else None
    return {
        "metric": metric,
        "host": key[0],
        "mount": key[1],
        "current_pct": round(pts[-1].value, 2),
        "slope_pct_per_day": round(fc.slope_per_day, 3),
        "hits_limit_at": hits_limit_at.isoformat().replace("+00:00", "Z") if hits_limit_at else None,
        "confidence": fc.confidence,
    }


def capacity_items(metrics: MetricsClient, scope, timeout_s: float, horizon_days: int) -> list[dict]:
    """Forecast disk, memory and CPU use per host (and mount) from the last 7 days.

    Also used by the "At risk" list (sentinel/correlate/risks.py)."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=7)
    items: list[dict] = []
    cap_metrics = ("disk_used_pct", "mem_used_pct", "cpu_used_pct")
    from sentinel.health.host_pct import FS_UTIL, MEM_UTIL, cpu_busy_query

    # The worker writes the *_used_pct series once a minute from host metrics. Until they
    # have history (new install), read the same values straight from the host metrics.
    direct = {
        "disk_used_pct": f"100 * max by (host_name, mountpoint) ({FS_UTIL})",
        "mem_used_pct": f"100 * max by (host_name) ({MEM_UTIL})",
        "cpu_used_pct": cpu_busy_query("host_name"),
    }

    def _read(metric: str) -> list:
        series = scoped_range(metrics, metric, start, end, 21600, scope)
        # Under a day of history (4 points at 6 h steps) cannot give a trend yet.
        if max((len(getattr(s, "points", []) or []) for s in series), default=0) < 4:
            series = scoped_range(metrics, direct[metric], start, end, 21600, scope) or series
        return series

    res = gather({m: (lambda metric=m: _read(metric)) for m in cap_metrics}, timeout_s=timeout_s)
    for metric in cap_metrics:
        items_or_series = res[metric]
        if isinstance(items_or_series, StoreUnavailable):
            continue
        grouped: dict[tuple[str, str], list[Sample]] = defaultdict(list)
        for s in items_or_series:
            host = s.labels.get("host") or s.labels.get("host_name") or s.labels.get("instance") or "unknown"
            mount = s.labels.get("mount") or s.labels.get("mountpoint") or s.labels.get("device") or ""
            if hasattr(s, "points"):
                for ts, val in s.points:
                    if val != val:  # NaN
                        continue
                    grouped[(host, mount)].append(Sample(labels=s.labels, value=val, at=ts, name=metric))
            else:
                grouped[(host, mount)].append(s)
        for key, series in grouped.items():
            item = _forecast_series(metric, key, series, horizon_days)
            if item is not None:
                items.append(item)
    return order_capacity_items(items)


@router.get("")
@cached_view(60.0)
def get_capacity(
    request: Request,
    horizon_days: int = Query(default=30, ge=30, le=90),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)
    items = capacity_items(request.app.state.metrics, request_scope(request), timeout_s, horizon_days)
    return {"horizon_days": horizon_days, "items": items}
