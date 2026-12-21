from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.config import Settings
from sentinel.db import get_session
from sentinel.inventory.loader import InventoryStore
from sentinel.reports.render import render_report
from sentinel.settings_store import SettingRow
from sentinel.stores.metrics import MetricsClient

router = APIRouter(prefix="/api/reports", tags=["reports"])


class ScheduleItem(BaseModel):
    kind: Literal["weekly", "monthly"]
    day: int = Field(ge=0, le=31)
    hour: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    timezone: str = "UTC"


class SchedulesUpdate(BaseModel):
    schedules: list[ScheduleItem] = Field(default_factory=list)


def effective_report_schedules(session: Session, settings: Settings) -> list[dict]:
    """Return saved report schedules when present, otherwise fall back to Settings.report_schedules."""
    row = session.scalars(select(SettingRow).where(SettingRow.section == "report_schedules")).first()
    if row and isinstance(row.data, dict) and "schedules" in row.data:
        return list(row.data["schedules"])
    return list(settings.report_schedules)


@router.get("")
def list_reports(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    from sentinel.demo.guard import hide_demo

    settings: Settings = request.app.state.settings
    schedules = hide_demo(
        effective_report_schedules(session, settings),
        lambda s: str(s.get("id") or s.get("name") or ""),
    )
    recipients = list(settings.report_recipients or settings.manager_emails)
    return {"schedules": schedules, "recipients": recipients}


@router.put("/schedules")
def save_schedules(
    body: SchedulesUpdate,
    user: SessionUser = Depends(require_role(Role.admin)),
    session: Session = Depends(get_session),
) -> dict:
    payload = [s.model_dump() for s in body.schedules]
    seen: set[tuple[str, int, int, int, str]] = set()
    for item in payload:
        sig = (
            str(item["kind"]),
            int(item["day"]),
            int(item["hour"]),
            int(item["minute"]),
            str(item["timezone"]).strip(),
        )
        if sig in seen:
            raise HTTPException(
                status_code=409,
                detail="Duplicate schedule: a schedule with the same kind, day, hour, minute and time zone already exists",
            )
        seen.add(sig)
    row = session.scalars(select(SettingRow).where(SettingRow.section == "report_schedules")).first()
    if row is None:
        row = SettingRow(section="report_schedules", data={"schedules": payload})
        session.add(row)
    else:
        row.data = {"schedules": payload}
    session.commit()
    record(session, user.username, "report_schedules.update", "report_schedules", {"count": len(payload)})
    return {"schedules": payload}


@router.get("/preview")
def preview_report(
    request: Request,
    kind: str = "weekly",
    _user: SessionUser = Depends(require_role(Role.viewer)),
):
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    apps = [app_id for app_id, af in store.current.apps.items() if af.enabled]
    report = render_report("monthly" if kind == "monthly" else "weekly", "current", {"apps": apps, "metrics": metrics})
    # render_report returns HTML unless a PDF renderer is passed; the scheduled email sends the same HTML.
    return Response(content=report, media_type="text/html; charset=utf-8")
