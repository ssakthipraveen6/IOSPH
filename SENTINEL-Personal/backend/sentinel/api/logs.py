from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.envscope import request_scope
from sentinel.stores.logs import LogQuery, LogStore
from sentinel.stores.metrics import StoreUnavailable

router = APIRouter(prefix="/api/logs", tags=["logs"])


def _parse_iso(val: str) -> datetime:
    cleaned = val.replace("Z", "+00:00").replace(" 00:00", "+00:00")
    dt = datetime.fromisoformat(cleaned)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _parse_bounds(
    from_ts: str | None,
    to_ts: str | None,
    before: str | None,
) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    end = _parse_iso(to_ts) if to_ts else now
    if before:
        b_dt = _parse_iso(before)
        if b_dt < end:
            end = b_dt
    start = _parse_iso(from_ts) if from_ts else end - timedelta(hours=1)
    if (now - start) > timedelta(days=30):
        raise HTTPException(status_code=400, detail="Logs are kept 30 days")
    return start, end


@router.get("")
def search_logs(
    request: Request,
    app: str | None = None,
    component: str | None = None,
    host: str | None = None,
    level: str | None = None,
    q: str | None = None,
    from_ts: str | None = Query(default=None, alias="from"),
    to_ts: str | None = Query(default=None, alias="to"),
    before: str | None = None,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    log_store: LogStore = request.app.state.log_store
    start, end = _parse_bounds(from_ts, to_ts, before)
    query = LogQuery(
        start=start,
        end=end,
        app=app,
        component=component,
        host=host,
        min_level=level,
        text=q,
        limit=200,
        components=sorted(request_scope(request).components),
    )
    try:
        lines = log_store.search(query)
    except StoreUnavailable:
        return {"lines": [], "next_before": None, "degraded": True}

    out = [
        {
            "at": line.at.isoformat().replace("+00:00", "Z"),
            "app": line.app,
            "component": line.component,
            "host": line.host,
            "level": line.level,
            "message": line.message,
            "attributes": line.attributes,
        }
        for line in lines
    ]
    next_before = out[-1]["at"] if out else None
    return {"lines": out, "next_before": next_before}


def _scoped_query(request: Request, start: datetime, end: datetime, app: str | None, component: str | None,
                  host: str | None, level: str | None, q: str | None) -> LogQuery:
    return LogQuery(
        start=start, end=end, app=app, component=component, host=host, min_level=level, text=q,
        components=sorted(request_scope(request).components),
    )


@router.get("/volume")
def log_volume(
    request: Request,
    app: str | None = None,
    component: str | None = None,
    host: str | None = None,
    level: str | None = None,
    q: str | None = None,
    from_ts: str | None = Query(default=None, alias="from"),
    to_ts: str | None = Query(default=None, alias="to"),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    """Matching lines per time bucket (about 60 buckets over the range)."""
    start, end = _parse_bounds(from_ts, to_ts, None)
    step = max(60, int((end - start).total_seconds() // 60))
    log_store: LogStore = request.app.state.log_store
    out = {"start": start.isoformat().replace("+00:00", "Z"), "end": end.isoformat().replace("+00:00", "Z"), "step_seconds": step}
    try:
        rows = log_store.volume(_scoped_query(request, start, end, app, component, host, level, q), step)
    except (StoreUnavailable, AttributeError, NotImplementedError):
        return {**out, "buckets": [], "degraded": True}
    buckets = []
    for at, count in rows:
        at_utc = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        buckets.append({"at": at_utc.isoformat().replace("+00:00", "Z"), "count": count})
    return {**out, "buckets": buckets}


@router.get("/facets")
def log_facets(
    request: Request,
    app: str | None = None,
    component: str | None = None,
    host: str | None = None,
    level: str | None = None,
    q: str | None = None,
    from_ts: str | None = Query(default=None, alias="from"),
    to_ts: str | None = Query(default=None, alias="to"),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    """Top values of app, component, host and level among the matching lines."""
    start, end = _parse_bounds(from_ts, to_ts, None)
    log_store: LogStore = request.app.state.log_store
    try:
        facets = log_store.facets(_scoped_query(request, start, end, app, component, host, level, q))
    except (StoreUnavailable, AttributeError, NotImplementedError):
        return {"app": [], "component": [], "host": [], "level": [], "degraded": True}
    return {k: [list(pair) for pair in v] for k, v in facets.items()}
