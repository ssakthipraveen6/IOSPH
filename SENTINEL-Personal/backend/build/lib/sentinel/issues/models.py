from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.db import Base, UtcDateTime


class IssueRow(Base):
    """One open Jira or GitHub issue of an app, as last read by the sync_issues job."""

    __tablename__ = "open_issues"

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # "<app>|<source>|<key>"
    app: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)  # jira | github
    key: Mapped[str] = mapped_column(Text, nullable=False)  # PLAT-12 or org/repo#34
    title: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str | None] = mapped_column(Text, nullable=True)
    kind: Mapped[str | None] = mapped_column(Text, nullable=True)  # Bug, Task, ... (Jira issue type)
    assignee: Mapped[str | None] = mapped_column(Text, nullable=True)
    labels: Mapped[list[Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=list)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True, index=True)
    synced_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
