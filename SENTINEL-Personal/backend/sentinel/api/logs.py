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


from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.orm import Session
import uuid

from sentinel.db import get_session
from sentinel.inventory.loader import InventoryStore
from sentinel.logs.query import QueryParseError, compile_clickhouse, eval_demo, extract_fields_from_line, parse_query
from sentinel.logs.saved import SavedSearchRow
from sentinel.predict.store import LogPatternRow
from sentinel.settings_store import SettingRow
from sentinel.stores.logs import ClickHouseLogStore, build_where


class LogQueryBody(BaseModel):
    q: str = ""
    from_ts: str | None = None
    to_ts: str | None = None
    app: str | None = None


@router.post("/query")
def run_log_query(
    body: LogQueryBody,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    start, end = _parse_bounds(body.from_ts, body.to_ts, None)
    try:
        ast = parse_query(body.q)
    except QueryParseError as exc:
        raise HTTPException(status_code=400, detail={"message": exc.message, "pos": exc.pos})

    log_store: LogStore = request.app.state.log_store
    base_q = LogQuery(
        start=start,
        end=end,
        app=body.app,
        limit=1000,
        components=sorted(request_scope(request).components),
    )

    store_target = log_store._target() if hasattr(log_store, "_target") else log_store
    if isinstance(store_target, ClickHouseLogStore):
        inv: InventoryStore = request.app.state.inventory_store
        field_defs: dict = {}
        if body.app and body.app in inv.current.apps:
            field_defs = {f.name: f for f in inv.current.apps[body.app].log_fields}
        scope_where, scope_params = build_where(base_q)
        sql, params, kind = compile_clickhouse(ast, scope_where, scope_params, field_defs=field_defs, database=store_target.database)
        try:
            res = store_target._query(sql, params)
        except StoreUnavailable as exc:
            return {"kind": kind, "columns": [], "rows": [], "degraded": True, "detail": str(exc)}
        cols = list(res.column_names) if hasattr(res, "column_names") else []
        rows = [dict(zip(cols, r)) for r in res.result_rows] if cols else []
        return {"kind": kind, "columns": cols, "rows": rows}

    try:
        lines = log_store.search(base_q)
    except StoreUnavailable:
        return {"kind": "lines", "columns": [], "rows": [], "degraded": True}
    return eval_demo(ast, lines)


class SavedSearchBody(BaseModel):
    name: str
    query: str
    range: str = "1h"
    shared: bool = False


@router.get("/saved")
def list_saved_searches(
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    rows = session.scalars(select(SavedSearchRow).order_by(desc(SavedSearchRow.updated_at))).all()
    visible = [r for r in rows if r.shared or r.owner == user.username or user.role == Role.admin]
    return {
        "searches": [
            {
                "id": r.id,
                "name": r.name,
                "owner": r.owner,
                "query": r.query,
                "range": r.range,
                "shared": r.shared,
            }
            for r in visible
        ]
    }


@router.post("/saved")
def create_saved_search(
    body: SavedSearchBody,
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    now = datetime.now(timezone.utc)
    row = SavedSearchRow(
        id=f"ss-{uuid.uuid4().hex[:12]}",
        name=body.name,
        owner=user.username,
        query=body.query,
        range=body.range,
        shared=body.shared,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.commit()
    return {"id": row.id, "name": row.name, "owner": row.owner, "query": row.query, "range": row.range, "shared": row.shared}


@router.put("/saved/{search_id}")
def update_saved_search(
    search_id: str,
    body: SavedSearchBody,
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    row = session.get(SavedSearchRow, search_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Saved search not found")
    if row.owner != user.username and user.role != Role.admin:
        raise HTTPException(status_code=403, detail="Only owner or admin may edit")
    row.name = body.name
    row.query = body.query
    row.range = body.range
    row.shared = body.shared
    row.updated_at = datetime.now(timezone.utc)
    session.commit()
    return {"id": row.id, "name": row.name, "owner": row.owner, "query": row.query, "range": row.range, "shared": row.shared}


@router.delete("/saved/{search_id}")
def delete_saved_search(
    search_id: str,
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    row = session.get(SavedSearchRow, search_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Saved search not found")
    if row.owner != user.username and user.role != Role.admin:
        raise HTTPException(status_code=403, detail="Only owner or admin may delete")
    session.delete(row)
    session.commit()
    return {"deleted": search_id}


@router.get("/tail")
def tail_logs(
    request: Request,
    q: str | None = None,
    after: str | None = None,
    limit: int = Query(default=500, ge=1, le=500),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    now = datetime.now(timezone.utc)
    start = _parse_iso(after) if after else now - timedelta(seconds=30)
    log_store: LogStore = request.app.state.log_store
    try:
        lines = log_store.search(
            LogQuery(
                start=start,
                end=now,
                text=q,
                limit=limit,
                components=sorted(request_scope(request).components),
            )
        )
    except StoreUnavailable:
        return {"lines": [], "degraded": True}
    return {
        "lines": [
            {
                "at": ln.at.isoformat().replace("+00:00", "Z"),
                "app": ln.app,
                "component": ln.component,
                "host": ln.host,
                "level": ln.level,
                "message": ln.message,
                "attributes": ln.attributes,
            }
            for ln in lines
        ]
    }


@router.get("/context")
def log_context(
    request: Request,
    at: str,
    host: str | None = None,
    component: str | None = None,
    before: int = Query(default=50, ge=1, le=200),
    after: int = Query(default=50, ge=1, le=200),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    target = _parse_iso(at)
    log_store: LogStore = request.app.state.log_store
    comps = sorted(request_scope(request).components)
    try:
        pre = log_store.search(
            LogQuery(start=target - timedelta(minutes=15), end=target, host=host, component=component, limit=before, components=comps)
        )
        post = log_store.search(
            LogQuery(start=target, end=target + timedelta(minutes=15), host=host, component=component, limit=after, components=comps)
        )
    except StoreUnavailable:
        return {"before": [], "after": [], "degraded": True}
    ser = lambda ln: {
        "at": ln.at.isoformat().replace("+00:00", "Z"),
        "app": ln.app,
        "component": ln.component,
        "host": ln.host,
        "level": ln.level,
        "message": ln.message,
    }
    return {"before": [ser(x) for x in pre], "after": [ser(x) for x in post]}


@router.get("/patterns")
def list_log_patterns(
    request: Request,
    app: str | None = None,
    component: str | None = None,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    scope = request_scope(request)
    q = select(LogPatternRow).order_by(desc(LogPatternRow.count_10m))
    if app:
        q = q.where(LogPatternRow.app == app)
    if component:
        q = q.where(LogPatternRow.component == component)
    rows = [r for r in session.scalars(q.limit(200)).all() if scope.has_home_app(r.app)]
    return {
        "patterns": [
            {
                "id": r.id,
                "app": r.app,
                "component": r.component,
                "template": r.template,
                "count_10m": r.count_10m,
                "baseline_10m": r.baseline_10m,
                "first_seen": r.first_seen.isoformat().replace("+00:00", "Z"),
                "flag": r.flag,
            }
            for r in rows
        ]
    }


class FieldTestBody(BaseModel):
    app: str
    line: str


@router.post("/fields/test")
def test_log_fields(
    body: FieldTestBody,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    inv: InventoryStore = request.app.state.inventory_store
    app_file = inv.current.apps.get(body.app)
    if app_file is None:
        raise HTTPException(status_code=404, detail="App not found")
    return {"fields": extract_fields_from_line(body.line, app_file.log_fields)}


class LogMetricRuleBody(BaseModel):
    name: str
    app: str
    query: str
    enabled: bool = True


@router.get("/rules")
def list_log_metric_rules(
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    row = session.get(SettingRow, "log_metric_rules")
    rules = row.data.get("rules", []) if (row and isinstance(row.data, dict)) else []
    return {"rules": rules}


@router.post("/rules")
def upsert_log_metric_rule(
    body: LogMetricRuleBody,
    _user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    row = session.get(SettingRow, "log_metric_rules")
    rules: list[dict] = list(row.data.get("rules", [])) if (row and isinstance(row.data, dict)) else []
    rules = [r for r in rules if r.get("name") != body.name]
    rules.append({"name": body.name, "app": body.app, "query": body.query, "enabled": body.enabled})
    if row is None:
        session.add(SettingRow(section="log_metric_rules", data={"rules": rules}))
    else:
        row.data = {"rules": rules}
    session.commit()
    return {"rules": rules}
