"""Renewal tracking for certificates, licences and credentials."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.renewals import RenewalRow

router = APIRouter(tags=["renewals"])


class RenewalUpdateBody(BaseModel):
    state: Literal["none", "requested", "issued", "deployed", "verified"]
    ticket: str | None = None
    owner: str | None = None


@router.get("/api/renewals")
def list_renewals(
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    rows = session.scalars(select(RenewalRow).order_by(RenewalRow.asset_id)).all()
    return {
        "renewals": [
            {
                "asset_id": r.asset_id,
                "state": r.state,
                "ticket": r.ticket,
                "owner": r.owner,
                "updated_by": r.updated_by,
                "updated_at": r.updated_at.isoformat().replace("+00:00", "Z"),
            }
            for r in rows
        ]
    }


@router.put("/api/renewals/{asset_id:path}")
def update_renewal(
    asset_id: str,
    body: RenewalUpdateBody,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    now = datetime.now(timezone.utc)
    existing = session.get(RenewalRow, asset_id)
    before = (
        {"state": existing.state, "ticket": existing.ticket, "owner": existing.owner}
        if existing is not None
        else None
    )
    if existing is None:
        existing = RenewalRow(
            asset_id=asset_id,
            state=body.state,
            ticket=body.ticket,
            owner=body.owner,
            updated_by=user.username,
            updated_at=now,
        )
        session.add(existing)
    else:
        existing.state = body.state
        existing.ticket = body.ticket
        existing.owner = body.owner
        existing.updated_by = user.username
        existing.updated_at = now
    session.commit()
    after = {"state": existing.state, "ticket": existing.ticket, "owner": existing.owner}
    record(session, user.username, "renewal.update", asset_id, {"before": before, "after": after})
    return {
        "asset_id": existing.asset_id,
        "state": existing.state,
        "ticket": existing.ticket,
        "owner": existing.owner,
        "updated_by": existing.updated_by,
        "updated_at": existing.updated_at.isoformat().replace("+00:00", "Z"),
    }
