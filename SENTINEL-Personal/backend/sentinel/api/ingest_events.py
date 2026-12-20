"""Signed build/deploy/change event intake (HMAC, idempotent by X-Sentinel-Event-Id)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from sentinel.api.guardrails import verify_webhook_hmac
from sentinel.db import get_session
from sentinel.event_intake import IngestEventIdRow
from sentinel.itsm.models import ChangeRow
from sentinel.secrets import get_secret

_MAX_INGEST_BYTES = 256 * 1024

router = APIRouter(tags=["ingest-events"])


class IngestEventBody(BaseModel):
    kind: Literal["build", "deploy", "change"]
    app: str
    component: str | None = None
    ref: str
    status: str
    started_at: datetime
    finished_at: datetime | None = None
    url: str | None = None
    actor: str | None = None


@router.post("/api/ingest/events")
async def ingest_signed_event(
    request: Request,
    x_sentinel_signature: str = Header(default=""),
    x_sentinel_timestamp: str = Header(default=""),
    x_sentinel_source: str = Header(default=""),
    x_sentinel_event_id: str = Header(default=""),
    session: Session = Depends(get_session),
) -> dict:
    settings = request.app.state.settings
    allowed = set(settings.webhook_sources or [])
    if not x_sentinel_source or x_sentinel_source not in allowed:
        raise HTTPException(status_code=401, detail="Unknown webhook source")
    if not x_sentinel_event_id:
        raise HTTPException(status_code=400, detail="Missing X-Sentinel-Event-Id header")
    raw = await request.body()
    if len(raw) > _MAX_INGEST_BYTES:
        raise HTTPException(status_code=413, detail="Webhook payload exceeds 256 KB limit")
    try:
        ts = int(x_sentinel_timestamp)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid X-Sentinel-Timestamp header")
    try:
        secret = get_secret(f"webhook-{x_sentinel_source}")
    except Exception:
        secret = ""
    if not secret or not verify_webhook_hmac(raw, x_sentinel_signature, secret, ts):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    existing = session.get(IngestEventIdRow, x_sentinel_event_id)
    if existing is not None:
        return {"accepted": True, "duplicate": True, "id": x_sentinel_event_id}

    try:
        payload = IngestEventBody.model_validate_json(raw)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid event payload: {exc}")

    now = datetime.now(timezone.utc)
    session.add(IngestEventIdRow(id=x_sentinel_event_id, source=x_sentinel_source, received_at=now))
    number = f"EVT-{x_sentinel_source.upper()}-{payload.ref}"[:120]
    ci = f"{payload.app}/{payload.component}" if payload.component else payload.app
    desc = f"[{payload.kind}] {payload.ref} ({payload.status})"
    if payload.actor:
        desc += f" by {payload.actor}"
    existing_chg = session.get(ChangeRow, number)
    if existing_chg is None:
        session.add(
            ChangeRow(
                number=number,
                ci=ci,
                short_description=desc,
                state=payload.status,
                planned_start=payload.started_at,
                planned_end=payload.finished_at,
                actual_start=payload.started_at,
                actual_end=payload.finished_at,
                closed_at=payload.finished_at,
            )
        )
    else:
        existing_chg.state = payload.status
        existing_chg.short_description = desc
        existing_chg.actual_end = payload.finished_at
        existing_chg.closed_at = payload.finished_at
    session.commit()
    return {"accepted": True, "duplicate": False, "source": x_sentinel_source, "id": x_sentinel_event_id, "change": number}
