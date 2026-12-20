"""Plan 19 tables: baselines, log_template_state, renewals, and audit_events hash chain columns."""
import sqlalchemy as sa
from alembic import op

revision = "0027_plan19_tables"
down_revision = "0026_subscriptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "baseline_models",
        sa.Column("key", sa.Text(), primary_key=True),
        sa.Column("window_days", sa.Integer(), nullable=False, server_default="21"),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("method", sa.Text(), nullable=False, server_default="hour_of_week"),
    )
    op.create_table(
        "log_template_state",
        sa.Column("app", sa.Text(), primary_key=True),
        sa.Column("state", sa.LargeBinary(), nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "renewals",
        sa.Column("asset_id", sa.Text(), primary_key=True),
        sa.Column("state", sa.Text(), nullable=False, server_default="none"),
        sa.Column("ticket", sa.Text(), nullable=True),
        sa.Column("owner", sa.Text(), nullable=True),
        sa.Column("updated_by", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    with op.batch_alter_table("audit_events") as batch:
        batch.add_column(sa.Column("prev_hash", sa.Text(), nullable=True))
        batch.add_column(sa.Column("row_hash", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("audit_events") as batch:
        batch.drop_column("row_hash")
        batch.drop_column("prev_hash")
    op.drop_table("renewals")
    op.drop_table("log_template_state")
    op.drop_table("baseline_models")
