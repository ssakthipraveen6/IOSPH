"""Add anomalies table plus entity on baselines and component on log_patterns."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0024_anomalies"
down_revision = "0023_open_issues"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "anomalies",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("app", sa.Text(), nullable=False),
        sa.Column("signal", sa.Text(), nullable=False),
        sa.Column("family", sa.Text(), nullable=False),
        sa.Column("entity_kind", sa.Text(), nullable=False),
        sa.Column("entity", sa.Text(), nullable=False),
        sa.Column("detector", sa.Text(), nullable=False),
        sa.Column("started", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended", sa.DateTime(timezone=True), nullable=True),
        sa.Column("peak_score", sa.Float(), nullable=False, server_default="0"),
        sa.Column("confidence", sa.Text(), nullable=False, server_default="low"),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("verdict", sa.Text(), nullable=True),
        sa.Column("verdict_by", sa.Text(), nullable=True),
        sa.Column("verdict_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("explain", sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"), nullable=True),
    )
    op.create_index("ix_anomalies_app_started", "anomalies", ["app", "started"])
    op.create_index("ix_anomalies_ended", "anomalies", ["ended"])

    op.add_column("baselines", sa.Column("entity", sa.Text(), nullable=False, server_default=""))
    op.add_column("log_patterns", sa.Column("component", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("log_patterns", "component")
    op.drop_column("baselines", "entity")
    op.drop_index("ix_anomalies_ended", table_name="anomalies")
    op.drop_index("ix_anomalies_app_started", table_name="anomalies")
    op.drop_table("anomalies")
