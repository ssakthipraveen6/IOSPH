import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import BigInteger, Integer, JSON, Text, desc, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.api.guardrails import compute_audit_hash
from sentinel.db import Base, UtcDateTime

# Fixed PostgreSQL advisory transaction lock key for serialising audit hash-chain appends across VMs.
_AUDIT_CHAIN_LOCK_KEY = 0x53454E54  # "SENT"


class AuditEvent(Base):
    """Append-only audit log entry."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    at: Mapped[datetime] = mapped_column(
        UtcDateTime(),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )
    actor: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=True,
    )
    prev_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    row_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    hashed_at: Mapped[str | None] = mapped_column(Text, nullable=True)


class ViewUsageRow(Base):
    """Lightweight per-user UI view open tracking (throttled to 1/user/view/min)."""

    __tablename__ = "view_usage"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    username: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    view_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    env: Mapped[str] = mapped_column(Text, nullable=False, default="staging")
    opened_at: Mapped[datetime] = mapped_column(
        UtcDateTime(),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )


def record(
    session: Session,
    actor: str,
    action: str,
    target: str,
    detail: dict[str, Any] | None = None,
    *,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append a new immutable audit event chained with SHA-256 and commit it."""
    bind = session.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _AUDIT_CHAIN_LOCK_KEY})
    now = datetime.now(timezone.utc)
    at_iso = now.isoformat().replace("+00:00", "Z")
    prev_row = session.scalar(select(AuditEvent.row_hash).order_by(desc(AuditEvent.id)).limit(1))
    prev_hash = prev_row if isinstance(prev_row, str) else ""
    merged_detail: dict[str, Any] | None = dict(detail) if detail is not None else None
    if before is not None or after is not None:
        merged_detail = dict(merged_detail or {})
        merged_detail["before"] = before
        merged_detail["after"] = after
    detail_json = json.dumps(merged_detail or {}, sort_keys=True)
    row_hash = compute_audit_hash(prev_hash, actor, action, target, detail_json, at_iso)
    event = AuditEvent(
        at=now,
        actor=actor,
        action=action,
        target=target,
        detail=merged_detail,
        prev_hash=prev_hash,
        row_hash=row_hash,
        hashed_at=at_iso,
    )
    session.add(event)
    session.commit()
    session.refresh(event)
    return event


def list_events(
    session: Session,
    limit: int = 200,
    actor: str | None = None,
    action_prefix: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[AuditEvent]:
    """Return audit events newest first, optionally filtered by actor, action prefix and time range."""
    stmt = select(AuditEvent).order_by(desc(AuditEvent.at), desc(AuditEvent.id)).limit(limit)
    if actor:
        stmt = stmt.where(AuditEvent.actor == actor)
    if action_prefix:
        stmt = stmt.where(AuditEvent.action.startswith(action_prefix))
    if since is not None:
        stmt = stmt.where(AuditEvent.at >= since)
    if until is not None:
        stmt = stmt.where(AuditEvent.at <= until)
    return list(session.scalars(stmt).all())


def export_audit_day(session: Session, day, archive_dir):
    """Write one UTC day of audit_events (with hash chain fields) to archive_dir/audit/daily/audit-YYYY-MM-DD.jsonl.gz."""
    from datetime import datetime as _dt, timedelta, timezone as _tz
    import gzip
    from pathlib import Path

    start = _dt(day.year, day.month, day.day, 0, 0, tzinfo=_tz.utc)
    end = start + timedelta(days=1)
    out_path = Path(archive_dir) / "audit" / "daily" / f"audit-{day.isoformat()}.jsonl.gz"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows = list(
        session.scalars(
            select(AuditEvent)
            .where(AuditEvent.at >= start, AuditEvent.at < end)
            .order_by(AuditEvent.id)
        ).all()
    )
    tmp_path = out_path.with_suffix(".gz.part")
    with gzip.open(tmp_path, "wt", encoding="utf-8") as fh:
        for r in rows:
            rec = {
                "id": r.id,
                "at": r.at.isoformat().replace("+00:00", "Z"),
                "hashed_at": r.hashed_at,
                "actor": r.actor,
                "action": r.action,
                "target": r.target,
                "detail": r.detail,
                "prev_hash": r.prev_hash,
                "row_hash": r.row_hash,
            }
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
    tmp_path.replace(out_path)
    return out_path
