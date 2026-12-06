"""Add db_query_stats and saved_searches tables."""
import sqlalchemy as sa
from alembic import op

revision = "0025_db_queries_and_saved_searches"
down_revision = "0024_anomalies"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "db_query_stats",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("component_id", sa.Text(), nullable=False),
        sa.Column("app", sa.Text(), nullable=False),
        sa.Column("queryid", sa.Text(), nullable=False),
        sa.Column("query_text", sa.Text(), nullable=False),
        sa.Column("bucket", sa.DateTime(timezone=True), nullable=False),
        sa.Column("calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("mean_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("rows_returned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("shared_blks_read", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_db_query_stats_comp_bucket", "db_query_stats", ["component_id", "bucket"])

    op.create_table(
        "saved_searches",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("range", sa.Text(), nullable=False, server_default="1h"),
        sa.Column("shared", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("saved_searches")
    op.drop_index("ix_db_query_stats_comp_bucket", table_name="db_query_stats")
    op.drop_table("db_query_stats")
