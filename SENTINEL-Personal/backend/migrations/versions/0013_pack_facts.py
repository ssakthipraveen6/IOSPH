"""add pack_facts table for app versions and licences

Revision ID: 0013_pack_facts
Revises: 0012_align_models
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa

revision = "0013_pack_facts"
down_revision = "0012_align_models"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pack_facts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("app", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("detail_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("app", "kind", "key", name="uq_pack_facts_app_kind_key"),
    )
    op.create_index("ix_pack_facts_app", "pack_facts", ["app"])


def downgrade() -> None:
    op.drop_index("ix_pack_facts_app", table_name="pack_facts")
    op.drop_table("pack_facts")
