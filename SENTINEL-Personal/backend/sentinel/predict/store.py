"""PostgreSQL storage for prediction results (baselines and log patterns)."""

from datetime import datetime
import hashlib
from typing import Any

from sqlalchemy import Float, Integer, JSON, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.db import Base, UtcDateTime
from sentinel.predict.baseline import Baseline


class BaselineRow(Base):
    """Hour-of-week baseline for one app signal (table from migration 0006)."""

    __tablename__ = "baselines"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    app: Mapped[str] = mapped_column(Text, nullable=False)
    signal: Mapped[str] = mapped_column(Text, nullable=False)
    median: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    mad: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)

    def to_baseline(self) -> Baseline:
        return Baseline(
            median={int(k): float(v) for k, v in (self.median or {}).items()},
            mad={int(k): float(v) for k, v in (self.mad or {}).items()},
        )


class LogPatternRow(Base):
    """Mined log template per app (table from migrations 0007 and 0011)."""

    __tablename__ = "log_patterns"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    app: Mapped[str] = mapped_column(Text, nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    first_seen: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    last_seen: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    count_10m: Mapped[int] = mapped_column(Integer, nullable=False)
    baseline_10m: Mapped[float] = mapped_column(Float, nullable=False)
    flag: Mapped[str | None] = mapped_column(Text, nullable=True)


def baseline_id(app: str, signal: str) -> str:
    return f"{app}:{signal}"


def pattern_id(app: str, template: str) -> str:
    return f"{app}:" + hashlib.sha1(template.encode("utf-8")).hexdigest()[:16]
