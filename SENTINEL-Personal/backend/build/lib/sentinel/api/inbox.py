from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import io

import openpyxl
from fastapi import Request, APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.audit import record
from sentinel.api.cache import cached_view
from sentinel.envscope import request_scope
from sentinel.alerts.engine import AlertRow
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.oncall.rota import RotaError, current_shift, import_rota, save_rota
from sentinel.timeutil import iso_utc as _iso

MAX_ROTA_BYTES = 2_000_000

router = APIRouter(tags=["inbox"])


@dataclass
class InboxItem:
    id: str
    severity: str
    component_id: str
    started_at: datetime
    acknowledged_by: str | None = None
    snoozed_until: datetime | None = None
    assigned_to: str | None = None
    escalated: bool = False


def check_escalations(
    items: list[InboxItem],
    now: datetime,
    secondary_email: str,
    send_fn: Callable[[InboxItem, str], None],
    after: timedelta = timedelta(minutes=15),
) -> None:
    """Escalate unacknowledged, unsnoozed critical items once they are ``after`` old."""
    for item in items:
        if item.severity != "critical" or item.acknowledged_by or item.escalated:
            continue
        if item.snoozed_until and now < item.snoozed_until:
            continue
        if (now - item.started_at) >= after:
            item.escalated = True
            send_fn(item, secondary_email)


@router.get("/api/oncall/template")
def download_template(_user: SessionUser = Depends(require_role(Role.viewer))):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Date", "Region", "Primary", "Secondary", "Manager"])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="oncall-template.xlsx"'},
    )


@router.get("/api/inbox")
@cached_view(10.0)
def list_inbox(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    rows = session.scalars(
        select(AlertRow).where(AlertRow.ended_at.is_(None)).order_by(AlertRow.started_at.desc())
    ).all()
    scope = request_scope(request)
    rows = [r for r in rows if scope.has_component(r.component_id)]
    items = [
        {
            "id": r.id,
            "rule_id": r.rule_id,
            "component_id": r.component_id,
            "severity": r.severity,
            "started_at": r.started_at.isoformat().replace("+00:00", "Z"),
            "last_value": r.last_value,
            "acknowledged_by": r.acknowledged_by,
            "acknowledged_at": _iso(r.acknowledged_at),
            "escalated_at": _iso(r.escalated_at),
            "noise": bool(getattr(r, "noise", False)),
        }
        for r in rows
    ]
    return {"items": items}


@router.post("/api/inbox/{alert_id}/ack")
def acknowledge_alert(
    alert_id: str,
    noise: bool = Query(default=False),
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    """Take ownership of an open alert. An acknowledged alert is not escalated."""
    row = session.get(AlertRow, alert_id)
    if row is None or row.ended_at is not None:
        raise HTTPException(status_code=404, detail="No open alert with that id")
    changed = False
    before = {"acknowledged_by": row.acknowledged_by, "noise": bool(getattr(row, "noise", False))}
    if row.acknowledged_by is None:
        row.acknowledged_by = user.username
        row.acknowledged_at = datetime.now(timezone.utc)
        changed = True
    if noise and not getattr(row, "noise", False):
        row.noise = True
        changed = True
    if changed:
        after = {"acknowledged_by": row.acknowledged_by, "noise": bool(getattr(row, "noise", False))}
        record(session, user.username, "alert.ack", alert_id, {"component": row.component_id}, before=before, after=after)
        session.commit()
    return {
        "id": row.id,
        "acknowledged_by": row.acknowledged_by,
        "acknowledged_at": _iso(row.acknowledged_at),
        "noise": bool(getattr(row, "noise", False)),
    }


@router.post("/api/inbox/{alert_id}/noise")
def mark_alert_noise(
    alert_id: str,
    noise: bool = Query(default=True),
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    """Mark or unmark an alert as noise (feeds Leadership alert precision %)."""
    row = session.get(AlertRow, alert_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No alert with that id")
    before = {"noise": bool(getattr(row, "noise", False))}
    row.noise = bool(noise)
    after = {"noise": bool(row.noise)}
    record(session, user.username, "alert.noise", alert_id, {"component": row.component_id}, before=before, after=after)
    session.commit()
    return {"id": row.id, "noise": bool(row.noise)}


@router.get("/api/oncall/current")
def get_current_oncall(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    settings = request.app.state.settings
    from sentinel.demo.guard import hide_demo
    from sentinel.envscope import current_env

    region = "DEMO" if current_env.get() == "stg_demo" else settings.oncall_region
    shift = current_shift(session, datetime.now(timezone.utc), region)
    if shift is None and current_env.get() == "stg_demo":
        shift = current_shift(session, datetime.now(timezone.utc), settings.oncall_region)
    if shift is not None and not hide_demo([shift], lambda s: s.primary):
        shift = None
    from sentinel.oncall.sync import last_sync

    sync = last_sync(session) if settings.rota_url and current_env.get() != "stg_demo" else None
    return {
        "region": settings.oncall_region,
        "escalation_after_min": settings.escalation_after_min,
        "fallback_email": settings.escalation_email or None,
        "rota_sync": None if not settings.rota_url else {
            "every_min": max(1, settings.rota_sync_interval_s // 60),
            "last": sync,
        },
        "shift": None if shift is None else {
            "date": shift.shift_date.isoformat(),
            "primary": shift.primary,
            "secondary": shift.secondary,
            "manager": shift.manager,
        },
    }


@router.post("/api/oncall/rota")
async def upload_rota(
    request: Request,
    fmt: str = Query(default="xlsx", pattern="^(xlsx|csv)$"),
    user: SessionUser = Depends(require_role(Role.manager)),
    session: Session = Depends(get_session),
) -> dict:
    """Upload the on-call rota (the downloaded template filled in) as the raw request body."""
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="The file is empty")
    if len(data) > MAX_ROTA_BYTES:
        raise HTTPException(status_code=413, detail="The rota file is larger than 2 MB")
    try:
        shifts = import_rota(data, fmt)  # type: ignore[arg-type]
    except RotaError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # not a readable workbook or CSV
        raise HTTPException(status_code=400, detail="Could not read the file as " + fmt.upper()) from exc
    saved = save_rota(session, shifts)
    record(session, user.username, "oncall.rota_upload", fmt, {"shifts": saved})
    session.commit()
    return {"saved": saved}
