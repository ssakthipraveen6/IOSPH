"""Idempotency ledger for signed build/deploy/change events (table from migration 0028)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Text
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.db import Base, UtcDateTime


class IngestEventIdRow(Base):
    """Idempotency ledger for signed webhook event intake (24h retention)."""

    __tablename__ = "ingest_event_ids"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    source: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    received_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False, index=True)
