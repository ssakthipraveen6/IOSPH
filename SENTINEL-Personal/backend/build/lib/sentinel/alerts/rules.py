from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import JSON, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.db import Base


@dataclass
class AlertRule:
    """Alert rule definition."""

    id: str
    name: str
    kind: Literal["threshold", "absence", "composite", "log", "check", "journey_failure", "baseline"]
    query: str
    op: Literal[">", ">=", "<", "<="]
    threshold: float
    for_s: int
    severity: Literal["warning", "critical"]
    scope: dict[str, str] = field(default_factory=dict)
    notify: list[str] = field(default_factory=list)
    all_of: list[str] = field(default_factory=list)


class AlertRuleRow(Base):
    """PostgreSQL storage for alert rules."""

    __tablename__ = "alert_rules"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    op: Mapped[str] = mapped_column(Text, nullable=False)
    threshold: Mapped[float] = mapped_column(nullable=False)
    for_s: Mapped[int] = mapped_column(Integer, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=dict)
    notify: Mapped[list[str]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=list)
    all_of: Mapped[list[str]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=list)
