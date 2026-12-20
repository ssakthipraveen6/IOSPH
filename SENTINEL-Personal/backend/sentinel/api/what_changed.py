"""GET /api/apps/{app}/what-changed: everything that changed for one app (Map side panel, app page)."""

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.envscope import request_scopes
from sentinel.whatchanged import what_changed

router = APIRouter(tags=["what-changed"])


@router.get("/api/apps/{app_id}/what-changed")
@cached_view(15.0)
def get_what_changed(
    app_id: str,
    request: Request,
    hours: int = Query(default=24, ge=1, le=168),
    component: str | None = None,
    host: str | None = None,
    session: Session = Depends(get_session),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict[str, Any]:
    scope, everything = request_scopes(request)
    if app_id not in everything.apps:
        raise HTTPException(status_code=404, detail=f"Unknown application '{app_id}'")
    if not scope.has_app(app_id):
        raise HTTPException(status_code=404, detail="Application is in the other environment")
    now = datetime.now(timezone.utc)
    inv = request.app.state.inventory_store.current
    items = what_changed(session, inv, app_id, now - timedelta(hours=hours), now, component=component, host=host)
    counts: dict[str, int] = {}
    for it in items:
        counts[it["source"]] = counts.get(it["source"], 0) + 1
    return {"app": app_id, "hours": hours, "items": items, "counts": counts,
            "generated_at": now.isoformat().replace("+00:00", "Z")}
