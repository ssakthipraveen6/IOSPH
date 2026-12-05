"""create login_failures table

Revision ID: 0009_login_failures
Revises: 0008_dashboards
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa

revision = "0009_login_failures"
down_revision = "0008_dashboards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "login_failures",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_login_failures_username", "login_failures", ["username"])


def downgrade() -> None:
    op.drop_index("ix_login_failures_username", table_name="login_failures")
    op.drop_table("login_failures")
