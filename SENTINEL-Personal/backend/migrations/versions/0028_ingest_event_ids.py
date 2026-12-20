"""Create ingest_event_ids table for idempotent webhook intake (Final Plan A8)."""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0028_ingest_event_ids"
down_revision = "0027_plan19_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ingest_event_ids",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ingest_event_ids_source", "ingest_event_ids", ["source"])
    op.create_index("ix_ingest_event_ids_received_at", "ingest_event_ids", ["received_at"])
    op.add_column("audit_events", sa.Column("hashed_at", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("audit_events", "hashed_at")
    op.drop_index("ix_ingest_event_ids_received_at", table_name="ingest_event_ids")
    op.drop_index("ix_ingest_event_ids_source", table_name="ingest_event_ids")
    op.drop_table("ingest_event_ids")
