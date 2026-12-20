"""Team subscriptions: people follow apps and get a daily email digest about them.

The digest is plain text (status, open problems, alerts and changes in the last 24 hours,
changes planned for the next 24 hours) with links back to SENTINEL. It is sent by the
worker job ``digest`` once a day at 03:00 UTC (08:30 IST) through the SMTP relay in settings.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Text, delete, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.db import Base, UtcDateTime

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_APPS = 50


class SubscriptionRow(Base):
    """One person following one app."""

    __tablename__ = "subscriptions"

    username: Mapped[str] = mapped_column(Text, primary_key=True)
    app: Mapped[str] = mapped_column(Text, primary_key=True)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)


def get_subscription(session: Session, username: str) -> dict[str, Any]:
    rows = session.scalars(select(SubscriptionRow).where(SubscriptionRow.username == username)).all()
    return {"email": rows[0].email if rows else "", "apps": sorted(r.app for r in rows)}


def set_subscription(session: Session, username: str, email: str, apps: list[str], now: datetime) -> dict[str, Any]:
    """Replace what ``username`` follows. Raises ValueError on a bad email or too many apps."""
    apps = sorted(set(apps))
    email = email.strip()
    if apps and not EMAIL_RE.match(email):
        raise ValueError("a valid email address is needed to follow apps")
    if len(apps) > MAX_APPS:
        raise ValueError(f"at most {MAX_APPS} apps")
    session.execute(delete(SubscriptionRow).where(SubscriptionRow.username == username))
    for app in apps:
        session.add(SubscriptionRow(username=username, app=app, email=email, created_at=now))
    session.commit()
    return {"email": email if apps else "", "apps": apps}


def recipients_by_email(session: Session, known_apps: set[str]) -> dict[str, list[str]]:
    """``{email: [apps]}`` over every subscriber (apps no longer in the inventory are left out)."""
    out: dict[str, set[str]] = defaultdict(set)
    for r in session.scalars(select(SubscriptionRow)).all():
        if r.app in known_apps and EMAIL_RE.match(r.email or ""):
            out[r.email.lower()].add(r.app)
    return {e: sorted(a) for e, a in sorted(out.items())}


def build_digest(session: Session, inv: Any, states: dict[str, Any], apps: list[str], now: datetime, public_url: str) -> str:
    """Plain-text digest for the given apps."""
    from sentinel.alerts.engine import AlertRow
    from sentinel.correlate.engine import ProblemRow
    from sentinel.health.rollup import app_status
    from sentinel.itsm.models import changes_between
    from sentinel.whatchanged import what_changed

    base = public_url.rstrip("/")
    since = now - timedelta(hours=24)
    problems = session.scalars(select(ProblemRow).where(ProblemRow.status == "open")).all()
    lines = [f"SENTINEL daily digest, {now.strftime('%d %b %Y %H:%M')} UTC", ""]
    for app_id in apps:
        app = inv.apps.get(app_id)
        if app is None:
            continue
        status = app_status(app_id, states, inv).status
        lines.append(f"== {app.name or app_id}: {status.replace('_', ' ').upper()} ==")
        lines.append(f"   {base}/apps/{app_id}")
        mine = [
            p for p in problems
            if p.root == f"app:{app_id}" or p.root.startswith(f"{app_id}/") or app_id in {str(a).removeprefix('app:') for a in (p.affected_apps or [])}
        ]
        lines.append(f"   Open problems: {len(mine)}")
        for p in mine[:3]:
            lines.append(f"     - {p.root} ({p.layer}) since {p.started_at.strftime('%d %b %H:%M')}  {base}/problems?problem={p.id}")
        alerts = session.scalars(
            select(AlertRow).where(AlertRow.component_id.like(f"{app_id}/%"), AlertRow.started_at >= since)
        ).all()
        crit = sum(1 for a in alerts if a.severity == "critical")
        lines.append(f"   Alerts in the last 24 h: {len(alerts)} ({crit} critical)")
        changed = what_changed(session, inv, app_id, since, now, limit=5)
        lines.append(f"   Changed in the last 24 h: {len(changed)}")
        for it in changed:
            lines.append(f"     - [{it['source']}] {it['title']}")
        cis = {app.snow_ci, *(c.snow_ci for c in app.components if c.snow_ci)}
        upcoming = [
            c for c in session.scalars(changes_between(now, now + timedelta(hours=24))).all()
            if c.ci in cis and c.planned_start and c.planned_start >= now
        ]
        lines.append(f"   Planned in the next 24 h: {len(upcoming)}")
        for c in upcoming[:3]:
            lines.append(f"     - {c.number}: {c.short_description} at {c.planned_start.strftime('%d %b %H:%M')} UTC")
        lines.append("")
    lines.append(f"Change what you follow: {base}/apps (Follow button on each app).")
    return "\n".join(lines)
