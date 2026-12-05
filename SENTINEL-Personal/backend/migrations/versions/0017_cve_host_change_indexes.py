"""Add the lookup indexes that the cve_findings and host_changes models declare."""
from alembic import op

revision = "0017_cve_host_change_indexes"
down_revision = "0016_cve_findings"
branch_labels = None
depends_on = None

_INDEXES = [
    ("ix_cve_findings_app", "cve_findings", "app"),
    ("ix_cve_findings_cve", "cve_findings", "cve"),
    ("ix_cve_findings_host", "cve_findings", "host"),
    ("ix_host_changes_app", "host_changes", "app"),
    ("ix_host_changes_at", "host_changes", "at"),
    ("ix_host_changes_host", "host_changes", "host"),
]


def upgrade() -> None:
    for name, table, column in _INDEXES:
        op.create_index(name, table, [column])


def downgrade() -> None:
    for name, table, _column in reversed(_INDEXES):
        op.drop_index(name, table_name=table)
