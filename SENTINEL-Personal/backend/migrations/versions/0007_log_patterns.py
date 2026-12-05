"""create log_patterns table

Revision ID: 0007_log_patterns
Revises: 0006_baselines
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa

revision = "0007_log_patterns"
down_revision = "0006_baselines"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "log_patterns",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("app", sa.Text(), nullable=False),
        sa.Column("template", sa.Text(), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count_10m", sa.Integer(), nullable=False),
        sa.Column("baseline_10m", sa.Float(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("log_patterns")
