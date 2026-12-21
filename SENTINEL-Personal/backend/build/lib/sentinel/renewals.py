"""Renewal state of certificates, licences and credentials (table from migration 0027)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Text
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.db import Base, UtcDateTime


class RenewalRow(Base):
    """Renewal lifecycle state for certificates, licences, and credentials."""

    __tablename__ = "renewals"

    asset_id: Mapped[str] = mapped_column(Text, primary_key=True)
    state: Mapped[str] = mapped_column(Text, nullable=False, default="none")
    ticket: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
