"""Real root on rejected problems, and incidents SENTINEL did not detect.

problems.actual_root records what really caused a problem when the operator rejects
SENTINEL's root. missed_detections holds ServiceNow incidents opened on a monitored CI
with no SENTINEL problem within 30 minutes, for the management "Missed by SENTINEL" table.
"""
import sqlalchemy as sa
from alembic import op

revision = "0022_verdict_root_missed"
down_revision = "0021_pack_facts_kind_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("problems", sa.Column("actual_root", sa.Text(), nullable=True))
    op.create_table(
        "missed_detections",
        sa.Column("incident", sa.Text(), primary_key=True),
        sa.Column("ci", sa.Text(), nullable=False),
        sa.Column("app", sa.Text(), nullable=True),
        sa.Column("component", sa.Text(), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("short_description", sa.Text(), nullable=False, server_default=""),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_missed_detections_opened_at", "missed_detections", ["opened_at"])


def downgrade() -> None:
    op.drop_table("missed_detections")
    op.drop_column("problems", "actual_root")
