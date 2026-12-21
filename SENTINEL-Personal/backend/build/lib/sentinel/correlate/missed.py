"""Incidents SENTINEL missed: ServiceNow incidents on a monitored CI with no problem near them.

A daily job reads the incidents opened in the last day on the CIs of the inventory and
keeps those with no SENTINEL problem on the same app that started up to 30 minutes
before or after. Management sees them in "Missed by SENTINEL"; each one is a check that
should exist or a dependency that is not in the map.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.correlate.engine import ProblemRow
from sentinel.db import Base, UtcDateTime

MATCH_WINDOW = timedelta(minutes=30)


class MissedDetectionRow(Base):
    __tablename__ = "missed_detections"

    incident: Mapped[str] = mapped_column(Text, primary_key=True)
    ci: Mapped[str] = mapped_column(Text, nullable=False)
    app: Mapped[str | None] = mapped_column(Text, nullable=True)
    component: Mapped[str | None] = mapped_column(Text, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False, index=True)
    short_description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    checked_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)


def ci_owners(inv) -> dict[str, tuple[str | None, str]]:
    """ServiceNow CI → (app or None for a shared item, component id; the app id for an app's own CI)."""
    out: dict[str, tuple[str | None, str]] = {}
    for app_id, app in inv.apps.items():
        if app.snow_ci:
            out[app.snow_ci] = (app_id, app_id)
    for cid, comp in inv.components.items():
        if comp.snow_ci:
            out[comp.snow_ci] = (cid.split("/", 1)[0], cid)
    for sid, item in inv.shared.items():
        if getattr(item, "snow_ci", None):
            out[item.snow_ci] = (None, f"shared/{sid}")
    return out


def find_missed(session: Session, incidents, inv, now: datetime) -> list[MissedDetectionRow]:
    """Incidents with no SENTINEL problem on the same app (or shared item) within 30 minutes."""
    owners = ci_owners(inv)
    found: list[MissedDetectionRow] = []
    for inc in incidents:
        if inc.opened_at is None or inc.ci not in owners:
            continue
        app, comp = owners[inc.ci]
        lo, hi = inc.opened_at - MATCH_WINDOW, inc.opened_at + MATCH_WINDOW
        problems = session.scalars(
            select(ProblemRow).where(ProblemRow.started_at >= lo, ProblemRow.started_at <= hi)
        ).all()
        matched = any(
            comp == p.root
            or comp in (p.affected_components or [])
            or (app is not None and f"app:{app}" in (p.affected_apps or []))
            for p in problems
        )
        if not matched:
            found.append(MissedDetectionRow(
                incident=inc.number, ci=inc.ci, app=app, component=comp, opened_at=inc.opened_at,
                short_description=inc.short_description or "", checked_at=now,
            ))
    return found


def record_missed(session: Session, rows: list[MissedDetectionRow]) -> int:
    added = 0
    for r in rows:
        if session.get(MissedDetectionRow, r.incident) is None:
            session.add(r)
            added += 1
    session.commit()
    return added
