from datetime import datetime, timedelta, timezone
import logging
import threading
from fastapi import APIRouter, Depends, HTTPException, Query, Request as FastAPIRequest
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from sentinel.correlate.engine import ProblemRow
from sentinel.envscope import request_scope
from sentinel.alerts.notify import send_email
from sentinel.approvals.policy import required_approvals
from sentinel.approvals.requests import (
    NotAllowed,
    Request,
    RequestRow,
    approve,
    emergency_override,
    reject,
    request_from_row,
)
from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.itsm.servicenow import ServiceNow
from sentinel.jobs.incidents import send_incident
from sentinel.secrets import get_secret

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/approvals", tags=["approvals"])


class ActionBody(BaseModel):
    reason: str = Field(..., min_length=10)


def _save_dc(row: RequestRow, req: Request) -> None:
    row.state = req.state
    row.subject = req.subject
    row.emergency = req.emergency
    row.approvals = [
        {"by": a.by, "role": a.role, "at": a.at.isoformat()}
        for a in req.approvals
    ]


def _now(request: FastAPIRequest) -> datetime:
    clock = getattr(request.app.state, "clock", None)
    return clock() if clock is not None else datetime.now(timezone.utc)


def _owner_region(request: FastAPIRequest, subject: dict) -> str:
    inv = request.app.state.inventory_store.current
    cid = str(subject.get("component_id", ""))
    if cid and cid in inv.components:
        comp = inv.components[cid]
        if comp.region and "/" in comp.region:
            return comp.region
        app_id = cid.split("/", 1)[0]
        if app_id in inv.apps and inv.apps[app_id].region:
            return inv.apps[app_id].region
        if comp.region:
            return comp.region
    return "UTC"


def _make_notifier(request: FastAPIRequest):
    custom = getattr(request.app.state, "notify_managers", None)
    settings = request.app.state.settings
    recipients = settings.manager_emails

    def _notify(msg: str) -> None:
        if custom is not None:
            custom(msg, recipients)
            return
        if not recipients:
            logger.warning("Manager notice not sent, manager_emails is empty: %s", msg)
            return
        # Send off the request thread so a slow mail relay never delays the approval.
        threading.Thread(
            target=send_email,
            args=(settings, "[SENTINEL] Approval notice", msg, list(recipients)),
            daemon=True,
        ).start()

    return _notify


@router.get("")
def list_requests(
    request: FastAPIRequest,
    days: int = Query(default=30, ge=1, le=365),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    now = _now(request)
    # Requests still waiting (pending or approved) always, plus the ones raised in the last `days` days.
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = session.scalars(
        select(RequestRow)
        .where(or_(RequestRow.state.in_(("pending", "approved")), RequestRow.created_at >= since))
        .order_by(RequestRow.created_at.desc())
    ).all()
    scope = request_scope(request)
    pids = {str((r.subject or {}).get("problem_id")) for r in rows if (r.subject or {}).get("problem_id")}
    roots = (
        {p.id: p.root for p in session.scalars(select(ProblemRow).where(ProblemRow.id.in_(pids))).all()}
        if pids
        else {}
    )
    out = []
    for r in rows:
        if not scope.has_subject(r.subject, roots):
            continue
        dc = request_from_row(r)
        region = _owner_region(request, r.subject or {})
        needed = required_approvals(dc, now, region, {})
        out.append(
            {
                "id": r.id,
                "kind": r.kind,
                "subject": r.subject,
                "priority": r.priority,
                "risk": r.risk,
                "requested_by": r.requested_by,
                "state": r.state,
                "emergency": r.emergency,
                "approvals": r.approvals or [],
                "needed_roles": needed,
            }
        )
    return {"requests": out}


def _resolve_snow(request: FastAPIRequest):
    snow = getattr(request.app.state, "servicenow", None)
    if snow is not None:
        return snow
    settings = request.app.state.settings
    if not settings.servicenow_url:
        return None
    return ServiceNow(
        settings.servicenow_url,
        get_secret(settings.servicenow_user_secret),
        get_secret(settings.servicenow_password_secret),
    )


def _maybe_send_incident(request: FastAPIRequest, session: Session, row: RequestRow, updated: Request) -> tuple[str | None, str | None]:
    if updated.kind != "incident" or updated.state != "approved":
        return None, None
    snow = _resolve_snow(request)
    if snow is None:
        return None, None
    inc_state = send_incident(
        row.id, request.app.state.engine, snow, _now(request), metrics=getattr(request.app.state, "metrics", None)
    )
    session.refresh(row)
    inc_num = (row.subject or {}).get("incident_number")
    return inc_state, inc_num


def apply_approve(request: FastAPIRequest, session: Session, row: RequestRow, user: SessionUser, via: str = "web") -> dict:
    """Approve with every policy rule (business hours, dual approval, manager notice) and send
    the ServiceNow incidents once fully approved. Used by the web route and by ChatOps.
    Raises NotAllowed when the policy refuses."""
    req_id = row.id
    settings = request.app.state.settings
    now = _now(request)
    region = _owner_region(request, row.subject or {})
    updated = approve(
        request_from_row(row),
        user,
        now,
        owner_region=region,
        settings=getattr(request.app.state, "approval_settings", {}),
        dual_approval_users=set(settings.dual_approval_users),
        on_dual_flag=lambda u: record(session, u, "request.dual_flag", req_id, {}),
        notify_managers=_make_notifier(request),
    )
    _save_dc(row, updated)
    session.commit()
    inc_state, inc_num = _maybe_send_incident(request, session, row, updated)
    action = "request.approve" if via == "web" else f"{via}.request.approve"
    record(session, user.username, action, req_id, {"state": updated.state, "incident_number": inc_num})
    resp: dict = {"id": req_id, "state": updated.state}
    if inc_state is not None:
        resp["incident_state"] = inc_state
    if inc_num is not None:
        resp["incident_number"] = inc_num
    return resp


def apply_reject(session: Session, row: RequestRow, user: SessionUser, reason: str, via: str = "web") -> dict:
    """Reject a request (operator or above). Used by the web route and by ChatOps."""
    updated = reject(request_from_row(row), user, reason)
    _save_dc(row, updated)
    session.commit()
    action = "request.reject" if via == "web" else f"{via}.request.reject"
    record(session, user.username, action, row.id, {"reason": reason})
    return {"id": row.id, "state": updated.state}


@router.post("/{req_id}/approve")
def approve_request(
    req_id: str,
    request: FastAPIRequest,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    row = session.get(RequestRow, req_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")
    try:
        return apply_approve(request, session, row, user)
    except NotAllowed as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/{req_id}/reject")
def reject_request(
    req_id: str,
    body: ActionBody,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    row = session.get(RequestRow, req_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")
    return apply_reject(session, row, user, body.reason)


@router.post("/{req_id}/override")
def override_request(
    req_id: str,
    body: ActionBody,
    request: FastAPIRequest,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    row = session.get(RequestRow, req_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")
    updated = emergency_override(
        request_from_row(row),
        user,
        body.reason,
        notify_managers=_make_notifier(request),
    )
    _save_dc(row, updated)
    session.commit()
    inc_state, inc_num = _maybe_send_incident(request, session, row, updated)
    record(session, user.username, "request.override", req_id, {"reason": body.reason, "incident_number": inc_num})
    resp: dict = {"id": req_id, "state": updated.state}
    if inc_state is not None:
        resp["incident_state"] = inc_state
    if inc_num is not None:
        resp["incident_number"] = inc_num
    return resp
