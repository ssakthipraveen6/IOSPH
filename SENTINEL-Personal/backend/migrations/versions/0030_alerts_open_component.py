"""Partial index for open alerts by component (final plan F4 / Plan 20 Q7).

Many pages ask "open alerts for this app" (component_id LIKE 'app/%' AND ended_at IS NULL).
text_pattern_ops lets PostgreSQL use the index for that prefix LIKE whatever the database
collation is. CONCURRENTLY builds it without locking writes to alerts, so it runs outside the
migration transaction. SQLite (dev) builds a plain partial index.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0030_alerts_open_component"
down_revision = "0029_view_usage"
branch_labels = None
depends_on = None

INDEX = "ix_alerts_open_component"


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            # An interrupted CONCURRENTLY build leaves an INVALID index that IF NOT EXISTS would
            # keep; drop it so the rerun builds a working one.
            invalid = bind.execute(
                sa.text(
                    "SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                    "WHERE c.relname = :n AND NOT i.indisvalid"
                ),
                {"n": INDEX},
            ).first()
            if invalid:
                op.drop_index(INDEX, table_name="alerts", postgresql_concurrently=True, if_exists=True)
            op.create_index(
                INDEX,
                "alerts",
                ["component_id"],
                postgresql_ops={"component_id": "text_pattern_ops"},
                postgresql_where=sa.text("ended_at IS NULL"),
                postgresql_concurrently=True,
                if_not_exists=True,
            )
    else:
        op.create_index(INDEX, "alerts", ["component_id"], sqlite_where=sa.text("ended_at IS NULL"))


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.drop_index(INDEX, table_name="alerts", postgresql_concurrently=True, if_exists=True)
    else:
        op.drop_index(INDEX, table_name="alerts")
