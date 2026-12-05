"""Alert acknowledgement and escalation columns, and the on-call rota table.

An open critical alert that nobody acknowledges is escalated to the secondary
on-call person after a set time. The rota is uploaded on the Alerts page.
"""
import sqlalchemy as sa
from alembic import op

revision = "0019_alert_ack_oncall"
down_revision = "0018_retention_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("alerts", sa.Column("acknowledged_by", sa.Text(), nullable=True))
    op.add_column("alerts", sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("alerts", sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "oncall_shifts",
        sa.Column("shift_date", sa.Date(), primary_key=True),
        sa.Column("region", sa.Text(), primary_key=True),
        sa.Column("primary", sa.Text(), nullable=False),
        sa.Column("secondary", sa.Text(), nullable=False),
        sa.Column("manager", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("oncall_shifts")
    op.drop_column("alerts", "escalated_at")
    op.drop_column("alerts", "acknowledged_at")
    op.drop_column("alerts", "acknowledged_by")
