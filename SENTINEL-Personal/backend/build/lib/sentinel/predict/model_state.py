"""Saved state of the anomaly baselines and the Drain3 log template miners (tables from migration 0027)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Integer, LargeBinary, Text
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.db import Base, UtcDateTime


class BaselineModelRow(Base):
    """Metadata for a fitted anomaly-detection baseline model."""

    __tablename__ = "baseline_models"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    window_days: Mapped[int] = mapped_column(Integer, nullable=False, default=21)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fitted_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    method: Mapped[str] = mapped_column(Text, nullable=False, default="hour_of_week")


class LogTemplateStateRow(Base):
    """Serialized Drain3 TemplateMiner state per application."""

    __tablename__ = "log_template_state"

    app: Mapped[str] = mapped_column(Text, primary_key=True)
    state: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    saved_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
