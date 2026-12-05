"""Add index on pack_facts(kind) for estate, counts and licences queries."""
from alembic import op

revision = "0021_pack_facts_kind_index"
down_revision = "0020_discovered_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_pack_facts_kind", "pack_facts", ["kind"])


def downgrade() -> None:
    op.drop_index("ix_pack_facts_kind", table_name="pack_facts")
