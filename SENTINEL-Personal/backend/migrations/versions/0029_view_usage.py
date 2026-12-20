"""Create view_usage table for per-user UI view usage tracking."""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0029_view_usage"
down_revision = "0028_ingest_event_ids"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "view_usage",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("view_id", sa.Text(), nullable=False),
        sa.Column("env", sa.Text(), nullable=False, server_default="staging"),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_view_usage_username", "view_usage", ["username"])
    op.create_index("ix_view_usage_view_id", "view_usage", ["view_id"])
    op.create_index("ix_view_usage_opened_at", "view_usage", ["opened_at"])


def downgrade() -> None:
    op.drop_index("ix_view_usage_opened_at", table_name="view_usage")
    op.drop_index("ix_view_usage_view_id", table_name="view_usage")
    op.drop_index("ix_view_usage_username", table_name="view_usage")
    op.drop_table("view_usage")
