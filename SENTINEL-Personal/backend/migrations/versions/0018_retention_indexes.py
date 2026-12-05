"""Indexes for the time and status filters, and requests.created_at.

The list pages and the daily retention purge filter these tables by time and
status. Without the indexes every such query reads the whole table, which gets
slower as months of history build up.
"""
import sqlalchemy as sa
from alembic import op

revision = "0018_retention_indexes"
down_revision = "0017_cve_host_change_indexes"
branch_labels = None
depends_on = None

_INDEXES = [
    ("ix_problems_status", "problems", "status"),
    ("ix_problems_started_at", "problems", "started_at"),
    ("ix_alerts_started_at", "alerts", "started_at"),
    ("ix_alerts_ended_at", "alerts", "ended_at"),
    ("ix_changes_planned_start", "changes", "planned_start"),
    ("ix_changes_planned_end", "changes", "planned_end"),
    ("ix_changes_actual_start", "changes", "actual_start"),
    ("ix_changes_actual_end", "changes", "actual_end"),
    ("ix_changes_closed_at", "changes", "closed_at"),
    ("ix_requests_state", "requests", "state"),
    ("ix_requests_created_at", "requests", "created_at"),
    ("ix_audit_events_at", "audit_events", "at"),
    ("ix_maintenance_windows_start", "maintenance_windows", "start"),
    ("ix_maintenance_windows_end", "maintenance_windows", "end"),
    ("ix_action_runs_ended_at", "action_runs", "ended_at"),
]


def upgrade() -> None:
    # Existing requests get the time of the upgrade, so the retention purge
    # keeps them for one full retention period from now.
    op.add_column(
        "requests",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    for name, table, column in _INDEXES:
        op.create_index(name, table, [column])


def downgrade() -> None:
    for name, table, _column in reversed(_INDEXES):
        op.drop_index(name, table_name=table)
    op.drop_column("requests", "created_at")
