from datetime import datetime
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from sentinel.audit import list_events
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def get_audit(
    actor: str | None = Query(default=None),
    action: str | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    _user: SessionUser = Depends(require_role(Role.admin)),
    session: Session = Depends(get_session),
) -> dict:
    from sentinel.demo.guard import hide_demo

    events = hide_demo(
        list_events(
            session,
            limit=limit,
            actor=actor,
            action_prefix=action,
            since=since,
            until=until,
        ),
        lambda e: e.actor,
    )
    return {
        "events": [
            {
                "id": e.id,
                "at": e.at.isoformat().replace("+00:00", "Z"),
                "actor": e.actor,
                "action": e.action,
                "target": e.target,
                "detail": e.detail,
            }
            for e in events
        ]
    }
