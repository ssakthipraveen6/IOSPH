from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import Select, Text, or_, select
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.db import Base, UtcDateTime


@dataclass
class Change:
    number: str
    ci: str
    short_description: str
    state: str
    planned_start: datetime | None
    planned_end: datetime | None
    actual_start: datetime | None = None
    actual_end: datetime | None = None
    closed_at: datetime | None = None


@dataclass
class Incident:
    number: str
    sys_id: str
    state: str
    ci: str = ""
    short_description: str = ""
    opened_at: datetime | None = None
    # ServiceNow priority as text ("1 - Critical"); see priority_label().
    priority: str = ""
    resolved_at: datetime | None = None
    # sys_id of the parent incident (SENTINEL links the owner team's INC to ours this way).
    parent_sys_id: str = ""
    assignment_group: str = ""


def priority_label(value: str | int | None) -> str:
    """ServiceNow priority ("1 - Critical", "1", 1) as "P1".."P5"; "" when unknown."""
    text = str(value or "").strip()
    if text[:1].isdigit() and text[0] in "12345":
        return f"P{text[0]}"
    return ""


@dataclass
class RequestItem:
    number: str
    ci: str
    short_description: str
    state: str


@dataclass
class IncidentDraft:
    short_description: str
    description: str
    assignment_group: str
    cmdb_ci: str
    priority: int
    correlation_id: str = ""


class ChangeRow(Base):
    """Synced ServiceNow change requests."""

    __tablename__ = "changes"

    number: Mapped[str] = mapped_column(Text, primary_key=True)
    ci: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    short_description: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    planned_start: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True, index=True)
    planned_end: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True, index=True)
    actual_start: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True, index=True)
    actual_end: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True, index=True)


_CHANGE_TIMES = ("planned_start", "planned_end", "actual_start", "actual_end", "closed_at")


def changes_between(since: datetime | None, until: datetime | None = None) -> Select:
    """Select the changes that touch the window [since, until].

    A change touches the window when at least one of its times is at or after
    `since` and at least one is at or before `until`. Each time column has an
    index, so the database reads only the matching rows instead of every change
    ever synced. A change with no times at all is left out.
    """
    cols = [getattr(ChangeRow, name) for name in _CHANGE_TIMES]
    stmt = select(ChangeRow)
    if since is not None:
        stmt = stmt.where(or_(*[c >= since for c in cols]))
    if until is not None:
        stmt = stmt.where(or_(*[c <= until for c in cols]))
    return stmt


def parse_snow_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    cleaned = val.strip().replace(" ", "T")
    if not cleaned.endswith("Z") and "+" not in cleaned:
        cleaned += "+00:00"
    return datetime.fromisoformat(cleaned.replace("Z", "+00:00")).astimezone(timezone.utc)
