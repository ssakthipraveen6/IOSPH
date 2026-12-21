"""Services and traces (phase 2, off until an app sets ``tracing.enabled``).

- ``GET /api/services``: every traced service with calls, errors, p95 and its app, plus the
  service map (who calls whom) for the window.
- ``GET /api/services/{name}``: one service's operations and its callers and callees.
- ``GET /api/traces``: recent sampled traces, filtered by service, operation, errors or duration.
- ``GET /api/traces/{trace_id}``: every span of one trace.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.envscope import request_scope
from sentinel.stores.metrics import StoreUnavailable
from sentinel.stores.traces import TraceQuery, to_dict

services_router = APIRouter(prefix="/api/services", tags=["traces"])
traces_router = APIRouter(prefix="/api/traces", tags=["traces"])


def _store(request: Request):
    store = getattr(request.app.state, "trace_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="Trace store not configured")
    return store


def _visible(scope, app: str | None) -> bool:
    return app is None or scope.has_app(app)


@services_router.get("")
@cached_view(30.0)
def list_services(
    request: Request,
    window_min: int = Query(default=60, ge=5, le=1440),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store = _store(request)
    scope = request_scope(request)
    try:
        services = [s for s in store.services(window_min) if _visible(scope, s.app)]
        names = {s.name for s in services}
        edges = [e for e in store.edges(window_min) if e.client in names or e.server in names]
    except StoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"Metrics store not reachable: {exc}") from exc
    return {"window_min": window_min, "services": [to_dict(s) for s in services], "edges": [to_dict(e) for e in edges]}


@services_router.get("/{name}")
@cached_view(30.0)
def get_service(
    name: str,
    request: Request,
    window_min: int = Query(default=60, ge=5, le=1440),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store = _store(request)
    scope = request_scope(request)
    try:
        svc = next((s for s in store.services(window_min) if s.name == name), None)
        if svc is None or not _visible(scope, svc.app):
            raise HTTPException(status_code=404, detail="Service not found")
        ops = store.operations(name, window_min)
        edges = store.edges(window_min)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except StoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"Metrics store not reachable: {exc}") from exc
    return {
        "service": to_dict(svc),
        "operations": [to_dict(o) for o in ops],
        "callers": [to_dict(e) for e in edges if e.server == name],
        "callees": [to_dict(e) for e in edges if e.client == name],
    }


@traces_router.get("")
def list_traces(
    request: Request,
    service: str | None = Query(default=None, max_length=200),
    operation: str | None = Query(default=None, max_length=300),
    errors: bool = False,
    min_ms: float | None = Query(default=None, ge=0),
    minutes: int = Query(default=60, ge=5, le=7 * 24 * 60),
    limit: int = Query(default=100, ge=1, le=500),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store = _store(request)
    scope = request_scope(request)
    end = datetime.now(timezone.utc)
    q = TraceQuery(start=end - timedelta(minutes=minutes), end=end, service=service, operation=operation,
                   errors_only=errors, min_ms=min_ms, limit=limit)
    try:
        items = [t for t in store.traces(q) if _visible(scope, t.app)]
    except StoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"Trace store not reachable: {exc}") from exc
    return {"traces": [to_dict(t) for t in items]}


@traces_router.get("/{trace_id}")
def get_trace(
    trace_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store = _store(request)
    try:
        spans = store.trace(trace_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except StoreUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"Trace store not reachable: {exc}") from exc
    if not spans:
        raise HTTPException(status_code=404, detail="Trace not found (it may not have been sampled, or is older than the retention)")
    start = min(s.started_at for s in spans)
    return {
        "trace_id": trace_id,
        "started_at": to_dict(spans[0])["started_at"],
        "duration_ms": round(max((s.started_at - start).total_seconds() * 1000 + s.duration_ms for s in spans), 2),
        "services": sorted({s.service for s in spans}),
        "error": any(s.error for s in spans),
        "spans": [{**to_dict(s), "offset_ms": round((s.started_at - start).total_seconds() * 1000, 2)} for s in spans],
    }
