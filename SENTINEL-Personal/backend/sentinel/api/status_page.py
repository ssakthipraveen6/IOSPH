from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.envscope import request_scope
from sentinel.api.topology import request_states
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.correlate.engine import ProblemRow
from sentinel.db import get_session
from sentinel.health.rollup import app_status
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import ChangeRow

router = APIRouter(prefix="/api/status", tags=["status-page"])


@router.get("")
def get_status_page(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    now = datetime.now(timezone.utc)
    states = request_states(request, now)

    tools = [
        {"app": app_id, "name": app_file.name, "status": app_status(app_id, states, store.current).status}
        for app_id, app_file in store.current.apps.items()
    ]

    scope = request_scope(request)
    open_problems = [
        p for p in session.scalars(
            select(ProblemRow).where(ProblemRow.status == "open").order_by(ProblemRow.started_at.desc())
        ).all()
        if scope.has_problem(p.root, p.affected_components)
    ]
    current_problems = [
        {
            "id": p.id,
            "root": p.root,
            "layer": p.layer,
            "affected_apps": p.affected_apps,
            "started_at": p.started_at.isoformat().replace("+00:00", "Z"),
            "likely_change": p.likely_change,
        }
        for p in open_problems
    ]

    horizon = now + timedelta(days=7)
    upcoming = select(ChangeRow).where(ChangeRow.planned_start >= now, ChangeRow.planned_start <= horizon)
    changes = [c for c in session.scalars(upcoming).all() if scope.has_ci(c.ci)]
    planned = [
        {
            "number": c.number,
            "ci": c.ci,
            "short_description": c.short_description,
            "planned_start": c.planned_start.isoformat().replace("+00:00", "Z") if c.planned_start else None,
        }
        for c in changes
        if c.planned_start and now <= c.planned_start <= horizon
    ]

    return {"tools": tools, "current_problems": current_problems, "planned_maintenance": planned}
