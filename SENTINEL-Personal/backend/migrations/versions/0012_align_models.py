"""align schema with the ORM models: JSON columns NOT NULL, index on changes.ci

`alembic check` in CI compares the models with the migrated database, so the
two can no longer drift apart silently.

Revision ID: 0012_align_models
Revises: 0011_log_pattern_flags
Create Date: 2026-11-29
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0012_align_models"
down_revision = "0011_log_pattern_flags"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

# table -> {column: empty value used to backfill NULLs}
_COLUMNS = {
    "alert_rules": {"scope": "{}", "notify": "[]", "all_of": "[]"},
    "baselines": {"median": "{}", "mad": "{}"},
    "dashboards": {"panels": "[]"},
    "maintenance_windows": {"scope": "{}"},
    "problems": {
        "candidates": "[]",
        "affected_components": "[]",
        "affected_apps": "[]",
        "at_risk_apps": "[]",
        "alerts": "[]",
    },
    "requests": {"subject": "{}", "approvals": "[]"},
    "settings": {"data": "{}"},
}


def upgrade() -> None:
    for table, cols in _COLUMNS.items():
        for col, empty in cols.items():
            op.execute(sa.text(f"UPDATE {table} SET {col} = '{empty}' WHERE {col} IS NULL"))
            op.alter_column(table, col, existing_type=_JSON, nullable=False)
    op.create_index("ix_changes_ci", "changes", ["ci"])


def downgrade() -> None:
    op.drop_index("ix_changes_ci", table_name="changes")
    for table, cols in _COLUMNS.items():
        for col in cols:
            op.alter_column(table, col, existing_type=_JSON, nullable=True)
