"""Links SENTINEL discovers itself (for example Avi pool members), kept in PostgreSQL.

Each link is upserted every time it is seen, so ``last_seen`` says how fresh it is. Links
older than ``link_max_age_days`` (correlation.yaml) are left out of the dependency map and
listed as stale on the drift report; the retention job does not need to touch them.
"""
from datetime import datetime, timedelta
from typing import Iterable

from sqlalchemy import JSON, Float, Text, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.db import Base, UtcDateTime
from sentinel.inventory.depmap import Link


class DiscoveredLinkRow(Base):
    __tablename__ = "discovered_links"

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # source|src|dst|kind
    source: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    src: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    dst: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    first_seen: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    last_seen: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, index=True)
    detail: Mapped[dict | None] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=dict, nullable=True)


def _key(ln: Link) -> str:
    return f"{ln.source}|{ln.src}|{ln.dst}|{ln.kind}"


def record_links(session: Session, links: Iterable[Link], now: datetime, detail: dict | None = None) -> int:
    """Insert new links and move ``last_seen`` on known ones. Returns how many were written."""
    n = 0
    for ln in links:
        key = _key(ln)
        row = session.get(DiscoveredLinkRow, key)
        if row is None:
            session.add(DiscoveredLinkRow(
                id=key, source=ln.source, kind=ln.kind, src=ln.src, dst=ln.dst,
                confidence=ln.confidence, first_seen=now, last_seen=now, detail=detail or {},
            ))
        else:
            row.last_seen = now
            row.confidence = ln.confidence
        n += 1
    return n


def load_links(session: Session, now: datetime, keep_days: int = 90) -> list[Link]:
    """Every link seen in the last ``keep_days`` days (the dependency map drops the older ones itself)."""
    rows = session.scalars(
        select(DiscoveredLinkRow).where(DiscoveredLinkRow.last_seen >= now - timedelta(days=keep_days))
    ).all()
    return [Link(r.src, r.dst, r.kind, r.source, r.confidence, r.last_seen) for r in rows]
