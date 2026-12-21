"""PostgreSQL storage for prediction results (baselines, log patterns, and anomalies)."""

from datetime import datetime
import hashlib
from typing import Any

from sqlalchemy import Float, Index, Integer, JSON, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.db import Base, UtcDateTime
from sentinel.predict.baseline import Baseline


class BaselineRow(Base):
    """Hour-of-week baseline for one app/signal/entity (tables 0006 + 0024)."""

    __tablename__ = "baselines"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    app: Mapped[str] = mapped_column(Text, nullable=False)
    signal: Mapped[str] = mapped_column(Text, nullable=False)
    entity: Mapped[str] = mapped_column(Text, nullable=False, default="")
    median: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    mad: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)

    def to_baseline(self) -> Baseline:
        return Baseline(
            median={int(k): float(v) for k, v in (self.median or {}).items()},
            mad={int(k): float(v) for k, v in (self.mad or {}).items()},
        )


class LogPatternRow(Base):
    """Mined log template per app/component (migrations 0007, 0011, 0024)."""

    __tablename__ = "log_patterns"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    app: Mapped[str] = mapped_column(Text, nullable=False)
    component: Mapped[str] = mapped_column(Text, nullable=False, default="")
    template: Mapped[str] = mapped_column(Text, nullable=False)
    first_seen: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    last_seen: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    count_10m: Mapped[int] = mapped_column(Integer, nullable=False)
    baseline_10m: Mapped[float] = mapped_column(Float, nullable=False)
    flag: Mapped[str | None] = mapped_column(Text, nullable=True)


class AnomalyRow(Base):
    """Detected anomaly across slowness, resource, logs, or errors (migration 0024)."""

    __tablename__ = "anomalies"
    __table_args__ = (Index("ix_anomalies_app_started", "app", "started"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    app: Mapped[str] = mapped_column(Text, nullable=False)
    signal: Mapped[str] = mapped_column(Text, nullable=False)
    family: Mapped[str] = mapped_column(Text, nullable=False)
    entity_kind: Mapped[str] = mapped_column(Text, nullable=False)
    entity: Mapped[str] = mapped_column(Text, nullable=False)
    detector: Mapped[str] = mapped_column(Text, nullable=False)
    started: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    last_seen: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    ended: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True, index=True)
    peak_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    confidence: Mapped[str] = mapped_column(Text, nullable=False, default="low")
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    verdict: Mapped[str | None] = mapped_column(Text, nullable=True)
    verdict_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    verdict_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    explain: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=True
    )


def baseline_id(app: str, signal: str, entity: str = "") -> str:
    return f"{app}:{signal}:{entity}" if entity else f"{app}:{signal}"


def pattern_id(app: str, template: str, component: str = "") -> str:
    prefix = f"{app}/{component}" if component else app
    return f"{prefix}:" + hashlib.sha1(template.encode("utf-8")).hexdigest()[:16]


def anomaly_id(app: str, signal: str, entity: str, started: datetime) -> str:
    raw = f"{app}|{signal}|{entity}|{started.isoformat()}"
    return "anom-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
