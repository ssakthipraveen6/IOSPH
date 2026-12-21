from datetime import datetime, timedelta, timezone
from typing import Literal
import uuid

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertRow
from sentinel.approvals.requests import RequestRow, request_from_row
from sentinel.correlate.drafts import send_approved_incident_request
from sentinel.itsm.servicenow import ServiceNow
from sentinel.secrets import get_secret
from sentinel.worker import JobContext

_BACKOFF_MIN = (2, 4, 8, 15, 30)


def send_incident(
    request_id: str,
    engine: Engine,
    snow: ServiceNow | None,
    now: datetime | None = None,
    metrics=None,
) -> Literal["sent", "queued"]:
    """Send an approved incident request to ServiceNow; queue with backoff if unavailable."""
    ts = now or datetime.now(timezone.utc)
    if snow is None:
        return "queued"

    with Session(engine) as s:
        row = s.get(RequestRow, request_id)
        if row is None or row.kind != "incident" or row.state != "approved":
            return "sent" if (row and row.state == "sent") else "queued"

        from sentinel.correlate.snapshot import incident_chart

        chart = incident_chart(metrics, str((row.subject or {}).get("component_id", "")), ts)
        updated = send_approved_incident_request(request_from_row(row), snow, chart)
        subj = dict(row.subject or {})
        if updated.state == "sent":
            row.state = "sent"
            subj.update(updated.subject)
            subj.pop("send_error", None)
            subj.pop("next_retry_at", None)
            row.subject = subj
            s.commit()
            return "sent"

        attempts = int(subj.get("send_attempts", 0)) + 1
        delay_m = _BACKOFF_MIN[min(attempts - 1, len(_BACKOFF_MIN) - 1)]
        subj["send_attempts"] = attempts
        subj["send_error"] = "ServiceNow unavailable"
        subj["next_retry_at"] = (ts + timedelta(minutes=delay_m)).isoformat()
        row.subject = subj
        s.commit()
        return "queued"


def send_pending_incidents(ctx: JobContext) -> None:
    """Retry approved incident requests waiting on ServiceNow."""
    if ctx.engine is None:
        return
    snow = ctx.snow
    if snow is None and ctx.settings.servicenow_url:
        snow = ServiceNow(
            ctx.settings.servicenow_url,
            get_secret(ctx.settings.servicenow_user_secret),
            get_secret(ctx.settings.servicenow_password_secret),
        )
    if snow is None:
        return

    with Session(ctx.engine) as s:
        rows = s.scalars(
            select(RequestRow).where(RequestRow.kind == "incident", RequestRow.state == "approved")
        ).all()
        ids_and_retry = [
            (r.id, (r.subject or {}).get("next_retry_at"), int((r.subject or {}).get("send_attempts", 0)))
            for r in rows
        ]

    waiting_10 = 0
    for req_id, next_retry, attempts in ids_and_retry:
        if attempts >= 10:
            waiting_10 += 1
        if next_retry:
            due = datetime.fromisoformat(str(next_retry))
            if due > ctx.now:
                continue
        res = send_incident(req_id, ctx.engine, snow, ctx.now, metrics=ctx.metrics)
        if res == "queued" and attempts + 1 >= 10:
            waiting_10 += 1

    if waiting_10 > 0:
        with Session(ctx.engine) as s:
            msg = f"ServiceNow unreachable: {waiting_10} incidents waiting"
            s.add(
                AlertRow(
                    id=str(uuid.uuid4()),
                    rule_id=msg,
                    component_id="sentinel/servicenow",
                    started_at=ctx.now,
                    ended_at=None,
                    severity="critical",
                    last_value=float(waiting_10),
                )
            )
            s.commit()
