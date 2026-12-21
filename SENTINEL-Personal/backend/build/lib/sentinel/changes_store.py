"""Host file change ingestion and storage."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import json

from sqlalchemy import Text, desc, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.db import Base, UtcDateTime
from sentinel.stores.logs import LogQuery, LogStore, StoreUnavailable

DEFAULT_NOISE_PATTERNS: tuple[str, ...] = ("builds/", "workspace/", ".tmp", ".lock")


class HostChangeRow(Base):
    """Persisted host file change event from sentinel-probe."""

    __tablename__ = "host_changes"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    host: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    app: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    component: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    change: Mapped[str] = mapped_column(Text, nullable=False)
    before_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    after_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False, index=True)


@dataclass
class HostChange:
    host: str
    app: str
    component: str
    path: str
    change: str
    at: datetime
    before_hash: str | None = None
    after_hash: str | None = None


def _is_noise(path: str, noise_patterns: list[str] | tuple[str, ...]) -> bool:
    return any(pat in path for pat in noise_patterns)


def ingest_host_changes(
    log_store: LogStore | None,
    session: Session | None,
    now: datetime,
    noise_patterns: list[str] | tuple[str, ...] = DEFAULT_NOISE_PATTERNS,
) -> list[HostChange]:
    if log_store is None:
        return []
    try:
        lines = log_store.search(LogQuery(start=now - timedelta(minutes=10), end=now, limit=2000))
    except StoreUnavailable:
        return []

    events: list[HostChange] = []
    for line in lines:
        attrs = dict(line.attributes or {})
        if attrs.get("event.name") != "file_changed":
            try:
                parsed = json.loads(line.message)
                if isinstance(parsed, dict) and parsed.get("event.name") == "file_changed":
                    attrs.update(parsed)
            except Exception:
                pass
        if attrs.get("event.name") != "file_changed":
            continue
        path = str(attrs.get("file.path", ""))
        if not path or _is_noise(path, noise_patterns):
            continue
        hc = HostChange(
            host=line.host,
            app=line.app,
            component=line.component,
            path=path,
            change=str(attrs.get("change", "modified")),
            at=line.at,
            before_hash=str(attrs.get("sha256_before", "")) or None,
            after_hash=str(attrs.get("sha256_after", "")) or None,
        )
        events.append(hc)
        if session is not None:
            rid = hashlib.sha256(f"{hc.host}:{hc.path}:{hc.at.isoformat()}:{hc.change}".encode("utf-8")).hexdigest()[:24]
            if session.get(HostChangeRow, rid) is None:
                session.add(
                    HostChangeRow(
                        id=rid,
                        host=hc.host,
                        app=hc.app,
                        component=hc.component,
                        path=hc.path,
                        change=hc.change,
                        before_hash=hc.before_hash,
                        after_hash=hc.after_hash,
                        at=hc.at,
                    )
                )
    if session is not None and events:
        session.commit()
    return events


def list_recent_host_changes(session: Session, limit: int = 200) -> list[HostChangeRow]:
    return list(session.scalars(select(HostChangeRow).order_by(desc(HostChangeRow.at)).limit(limit)).all())
