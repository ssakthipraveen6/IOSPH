from datetime import datetime, timezone

from sqlalchemy import Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.db import Base, UtcDateTime


class PackFactRow(Base):
    """Latest version and licence facts collected from product APIs."""

    __tablename__ = "pack_facts"
    __table_args__ = (UniqueConstraint("app", "kind", "key", name="uq_pack_facts_app_kind_key"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    app: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False, index=True)  # "version" | "licence"
    key: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    detail_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False, default=lambda: datetime.now(timezone.utc))
