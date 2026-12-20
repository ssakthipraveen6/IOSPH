"""Follow apps and get a daily digest: GET/PUT /api/subscriptions (the signed-in person's own)."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.subscriptions import get_subscription, set_subscription

router = APIRouter(prefix="/api/subscriptions", tags=["subscriptions"])


class SubscriptionBody(BaseModel):
    email: str = ""
    apps: list[str] = Field(default_factory=list)


@router.get("")
def my_subscription(
    session: Session = Depends(get_session),
    user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict[str, Any]:
    return {**get_subscription(session, user.username), "digest_at_utc": "03:00"}


@router.put("")
def update_subscription(
    body: SubscriptionBody,
    request: Request,
    session: Session = Depends(get_session),
    user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict[str, Any]:
    everything = request.app.state.inventory_store.everything
    unknown = [a for a in body.apps if a not in everything.apps]
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown application(s): {', '.join(sorted(unknown))}")
    try:
        out = set_subscription(session, user.username, body.email, body.apps, datetime.now(timezone.utc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    record(session, user.username, "subscriptions.update", ",".join(out["apps"]) or "-", {"count": len(out["apps"])})
    return {**out, "digest_at_utc": "03:00"}
