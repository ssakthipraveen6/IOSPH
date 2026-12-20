from datetime import datetime, timedelta, timezone
import uuid
from fastapi import Request, APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from sentinel.envscope import request_scope
from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.maintenance import MaintenanceWindowRow

router = APIRouter(prefix="/api/maintenance", tags=["maintenance"])


class MaintenanceBody(BaseModel):
    scope: dict[str, str]
    start: datetime
    end: datetime
    reason: str


def _serialize_window(w: MaintenanceWindowRow) -> dict:
    return {
        "id": w.id,
        "scope": w.scope,
        "start": w.start.isoformat().replace("+00:00", "Z"),
        "end": w.end.isoformat().replace("+00:00", "Z") if w.end else None,
        "reason": w.reason,
        "created_by": w.created_by,
    }


@router.get("")
def list_windows(
    request: Request,
    days: int = Query(default=30, ge=1, le=365),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    scope = request_scope(request)
    # Current and upcoming windows, plus the ones that ended in the last `days` days.
    since = datetime.now(timezone.utc) - timedelta(days=days)
    stmt = (
        select(MaintenanceWindowRow)
        .where(or_(MaintenanceWindowRow.end.is_(None), MaintenanceWindowRow.end >= since))
        .order_by(MaintenanceWindowRow.start.desc())
    )
    rows = [w for w in session.scalars(stmt).all() if scope.has_maintenance(w.scope)]
    return {"windows": [_serialize_window(w) for w in rows]}


@router.post("")
def create_window(
    body: MaintenanceBody,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    row = MaintenanceWindowRow(
        id=str(uuid.uuid4()),
        scope=body.scope,
        start=body.start,
        end=body.end,
        reason=body.reason,
        created_by=user.username,
    )
    session.add(row)
    session.commit()
    record(
        session,
        user.username,
        "maintenance.create",
        row.id,
        {"reason": body.reason},
        before=None,
        after=_serialize_window(row),
    )
    return {"id": row.id}
