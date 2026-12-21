from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy import Boolean, Integer, JSON, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.approvals.policy import is_business_hours, required_approvals
from sentinel.auth.roles import ROLE_RANK, Role, SessionUser
from sentinel.db import Base, UtcDateTime


class NotAllowed(PermissionError):
    """Raised when an approval action violates policy."""


@dataclass
class Approval:
    by: str
    role: str
    at: datetime


@dataclass
class Request:
    id: str
    kind: Literal["incident", "fix_action"]
    subject: dict[str, Any]
    priority: int | None
    risk: Literal["low", "normal"] | None
    requested_by: str
    state: Literal["pending", "approved", "rejected", "sent", "running", "done", "failed"] = "pending"
    approvals: list[Approval] = field(default_factory=list)
    emergency: bool = False


class RequestRow(Base):
    """PostgreSQL storage for approval requests."""

    __tablename__ = "requests"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    subject: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=dict)
    priority: Mapped[int | None] = mapped_column(Integer, nullable=True)
    risk: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, default="pending", index=True)
    approvals: Mapped[list[dict[str, Any]]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=list)
    emergency: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # When the request was raised. Used for the list window and the retention purge.
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime(), nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )


def request_from_row(row: RequestRow) -> Request:
    """The stored request as the dataclass the approval rules work on."""
    approvals = [
        Approval(by=a["by"], role=a["role"], at=datetime.fromisoformat(a["at"]))
        for a in (row.approvals or [])
    ]
    return Request(
        id=row.id,
        kind=row.kind,  # type: ignore[arg-type]
        subject=row.subject or {},
        priority=row.priority,
        risk=row.risk,  # type: ignore[arg-type]
        requested_by=row.requested_by,
        state=row.state,  # type: ignore[arg-type]
        approvals=approvals,
        emergency=row.emergency,
    )


def approve(
    req: Request,
    user: SessionUser,
    now: datetime,
    owner_region: str = "UTC",
    settings: dict[str, Any] | None = None,
    dual_approval_users: set[str] | None = None,
    on_dual_flag: Callable[[str], None] | None = None,
    notify_managers: Callable[[str], None] | None = None,
) -> Request:
    if user.username == req.requested_by:
        raise NotAllowed("You cannot approve your own request")
    if ROLE_RANK[user.role] < ROLE_RANK[Role.operator]:
        raise NotAllowed("Needs an operator")

    cfg = settings or {}
    needed = required_approvals(req, now, owner_region, cfg)

    already_by_user = any(a.by == user.username for a in req.approvals)
    if already_by_user:
        if dual_approval_users and user.username in dual_approval_users:
            if on_dual_flag:
                on_dual_flag(user.username)
        else:
            raise NotAllowed("You cannot approve the same request twice")

    # Determine which slot this user satisfies
    if len(req.approvals) == 0:
        slot = needed[0]
    elif len(req.approvals) < len(needed):
        slot = needed[len(req.approvals)]
        if slot == "manager" and ROLE_RANK[user.role] < ROLE_RANK[Role.manager]:
            raise NotAllowed("Needs a manager")
    else:
        raise NotAllowed("Request already has all required approvals")

    new_approvals = [*req.approvals, Approval(by=user.username, role=slot, at=now)]
    new_state = "approved" if len(new_approvals) >= len(needed) else "pending"

    if (
        new_state == "approved"
        and req.kind == "fix_action"
        and req.risk == "normal"
        and not is_business_hours(now, owner_region, cfg)
        and notify_managers is not None
    ):
        notify_managers(f"Off-hours fix action {req.id} approved by {user.username}")

    return Request(
        id=req.id,
        kind=req.kind,
        subject=req.subject,
        priority=req.priority,
        risk=req.risk,
        requested_by=req.requested_by,
        state=new_state,  # type: ignore[arg-type]
        approvals=new_approvals,
        emergency=req.emergency,
    )


def reject(req: Request, user: SessionUser, reason: str) -> Request:
    if ROLE_RANK[user.role] < ROLE_RANK[Role.operator]:
        raise NotAllowed("Needs an operator")
    return Request(
        id=req.id,
        kind=req.kind,
        subject={**req.subject, "reject_reason": reason},
        priority=req.priority,
        risk=req.risk,
        requested_by=req.requested_by,
        state="rejected",
        approvals=list(req.approvals),
        emergency=req.emergency,
    )


def emergency_override(
    req: Request,
    user: SessionUser,
    reason: str,
    notify_managers: Callable[[str], None] | None = None,
) -> Request:
    if ROLE_RANK[user.role] < ROLE_RANK[Role.operator]:
        raise NotAllowed("Needs an operator")
    now = datetime.now(timezone.utc)
    if notify_managers is not None:
        notify_managers(f"Emergency override on {req.id} by {user.username}: {reason}")
    return Request(
        id=req.id,
        kind=req.kind,
        subject={**req.subject, "override_reason": reason},
        priority=req.priority,
        risk=req.risk,
        requested_by=req.requested_by,
        state="approved",
        approvals=[*req.approvals, Approval(by=user.username, role="operator", at=now)],
        emergency=True,
    )
