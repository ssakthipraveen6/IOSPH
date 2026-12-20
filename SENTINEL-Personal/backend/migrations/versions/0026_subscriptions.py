"""Add the subscriptions table (people follow apps for the daily digest)."""
import sqlalchemy as sa
from alembic import op

revision = "0026_subscriptions"
down_revision = "0025_db_queries_and_saved_searches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "subscriptions",
        sa.Column("username", sa.Text(), primary_key=True),
        sa.Column("app", sa.Text(), primary_key=True),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("subscriptions")
