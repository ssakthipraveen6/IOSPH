from fastapi import Request, APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.envscope import request_scope
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.correlate.engine import ProblemRow
from sentinel.db import get_session

router = APIRouter(prefix="/api/history", tags=["history"])


@router.get("")
def list_history(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    scope = request_scope(request)
    rows = [
        r for r in session.scalars(select(ProblemRow).order_by(ProblemRow.started_at.desc()).limit(1000)).all()
        if scope.has_problem(r.root, r.affected_components)
    ][:200]
    incidents = [
        {
            "id": r.id,
            "status": r.status,
            "root": r.root,
            "layer": r.layer,
            "confidence": r.confidence,
            "affected_apps": r.affected_apps,
            "started_at": r.started_at.isoformat().replace("+00:00", "Z"),
            "likely_change": r.likely_change,
            "verdict": r.verdict,
        }
        for r in rows
    ]
    return {"incidents": incidents}
