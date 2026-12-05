"""Links SENTINEL discovers itself (Avi pool members and others) for the estate map.

Each row is one link, upserted whenever it is seen again, so last_seen shows how fresh it is.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0020_discovered_links"
down_revision = "0019_alert_ack_oncall"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "discovered_links",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("src", sa.Text(), nullable=False),
        sa.Column("dst", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("detail", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=True),
    )
    op.create_index("ix_discovered_links_source", "discovered_links", ["source"])
    op.create_index("ix_discovered_links_src", "discovered_links", ["src"])
    op.create_index("ix_discovered_links_dst", "discovered_links", ["dst"])
    op.create_index("ix_discovered_links_last_seen", "discovered_links", ["last_seen"])


def downgrade() -> None:
    op.drop_table("discovered_links")
