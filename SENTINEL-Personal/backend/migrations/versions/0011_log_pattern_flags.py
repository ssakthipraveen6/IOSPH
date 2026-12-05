"""add last_seen and flag to log_patterns

Revision ID: 0011_log_pattern_flags
Revises: 0010_action_runs
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa

revision = "0011_log_pattern_flags"
down_revision = "0010_action_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("log_patterns", sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True))
    op.add_column("log_patterns", sa.Column("flag", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("log_patterns", "flag")
    op.drop_column("log_patterns", "last_seen")
