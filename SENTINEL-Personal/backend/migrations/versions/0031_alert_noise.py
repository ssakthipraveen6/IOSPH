"""Add noise flag to alerts table for alert precision tracking (R14 / E5.2)."""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0031_alert_noise"
down_revision = "0030_alerts_open_component"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "alerts",
        sa.Column("noise", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("alerts", "noise")
