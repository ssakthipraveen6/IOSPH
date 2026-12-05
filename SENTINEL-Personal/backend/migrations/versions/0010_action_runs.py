"""create action_runs table

Revision ID: 0010_action_runs
Revises: 0009_login_failures
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa

revision = "0010_action_runs"
down_revision = "0009_login_failures"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "action_runs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=False),
        sa.Column("component_id", sa.Text(), nullable=False),
        sa.Column("action_id", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("output_tail", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("run_by", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_action_runs_request_id", "action_runs", ["request_id"])


def downgrade() -> None:
    op.drop_index("ix_action_runs_request_id", table_name="action_runs")
    op.drop_table("action_runs")
