"""``GET /api/dynatrace/problems``: open Dynatrace problems (optional feed, filled by sync_dynatrace)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.connectors.dynatrace_sync import load
from sentinel.db import get_session
from sentinel.demo.guard import hide_demo
from sentinel.envscope import request_scope

router = APIRouter(prefix="/api/dynatrace", tags=["dynatrace"])


@router.get("/problems")
def get_problems(
    request: Request,
    app: str | None = Query(default=None, max_length=100),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    settings = request.app.state.settings
    scope = request_scope(request)
    data = load(session)
    items = []
    for item in hide_demo(data.get("items") or [], lambda i: str(i.get("id", ""))):
        apps = [a for a in item.get("apps") or [] if scope.has_home_app(a)]
        if item.get("apps") and not apps:
            continue  # all of its apps are in the other environment
        if app is not None and app not in apps:
            continue
        items.append({**item, "apps": apps})
    items.sort(key=lambda i: i.get("started_at") or "", reverse=True)
    return {
        "configured": bool(settings.dynatrace_url),
        "sync": data.get("sync"),
        "items": items,
    }
