"""Daily purge of old history in PostgreSQL.

Without it the problems, alerts, changes, audit and request tables grow for ever,
and the pages that read them get slower every month. Open items (open problems,
firing alerts, pending or approved requests, current maintenance) are never
deleted, whatever their age.

Rows are deleted in batches so one run never holds a long lock.
"""
from __future__ import annotations

import gzip
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

BATCH = 5000


@dataclass(frozen=True)
class _Rule:
    table: str
    model: Any
    key: Any
    condition: Any  # callable(cutoff) -> SQL condition


def _rules() -> list[_Rule]:
    from sentinel.actions.runner import ActionRunRow
    from sentinel.alerts.engine import AlertRow
    from sentinel.approvals.requests import RequestRow
    from sentinel.changes_store import HostChangeRow
    from sentinel.correlate.engine import ProblemRow
    from sentinel.correlate.missed import MissedDetectionRow
    from sentinel.inventory.links import DiscoveredLinkRow
    from sentinel.itsm.models import ChangeRow
    from sentinel.jobs.db_jobs import DbQueryStatRow
    from sentinel.maintenance import MaintenanceWindowRow
    from sentinel.predict.store import AnomalyRow
    from sentinel.security.scan import CveFindingRow

    change_times = [
        ChangeRow.planned_start,
        ChangeRow.planned_end,
        ChangeRow.actual_start,
        ChangeRow.actual_end,
        ChangeRow.closed_at,
    ]

    return [
        _Rule("problems", ProblemRow, ProblemRow.id,
              lambda c: and_(ProblemRow.status != "open", ProblemRow.started_at < c)),
        _Rule("alerts", AlertRow, AlertRow.id,
              lambda c: and_(AlertRow.ended_at.is_not(None), AlertRow.ended_at < c)),
        _Rule("anomalies", AnomalyRow, AnomalyRow.id,
              lambda c: and_(AnomalyRow.ended.is_not(None), AnomalyRow.ended < c)),
        _Rule("db_query_stats", DbQueryStatRow, DbQueryStatRow.id,
              lambda c: DbQueryStatRow.bucket < c),
        # A change goes once every time it has is older than the cutoff.
        _Rule("changes", ChangeRow, ChangeRow.number,
              lambda c: and_(
                  or_(*[t.is_not(None) for t in change_times]),
                  *[or_(t.is_(None), t < c) for t in change_times],
              )),
        _Rule("requests", RequestRow, RequestRow.id,
              lambda c: and_(RequestRow.state.not_in(("pending", "approved")), RequestRow.created_at < c)),
        _Rule("action_runs", ActionRunRow, ActionRunRow.id, lambda c: ActionRunRow.ended_at < c),
        _Rule("maintenance_windows", MaintenanceWindowRow, MaintenanceWindowRow.id,
              lambda c: and_(MaintenanceWindowRow.end.is_not(None), MaintenanceWindowRow.end < c)),
        _Rule("host_changes", HostChangeRow, HostChangeRow.id, lambda c: HostChangeRow.at < c),
        _Rule("discovered_links", DiscoveredLinkRow, DiscoveredLinkRow.id, lambda c: DiscoveredLinkRow.last_seen < c),
        _Rule("missed_detections", MissedDetectionRow, MissedDetectionRow.incident,
              lambda c: MissedDetectionRow.opened_at < c),
        _Rule("cve_findings", CveFindingRow, CveFindingRow.id,
              lambda c: and_(CveFindingRow.closed_at.is_not(None), CveFindingRow.closed_at < c)),
    ]


def _purge(session: Session, model: Any, key: Any, condition: Any) -> int:
    total = 0
    while True:
        ids = session.scalars(select(key).where(condition).limit(BATCH)).all()
        if not ids:
            return total
        session.execute(delete(model).where(key.in_(ids)))
        session.commit()
        total += len(ids)
        if len(ids) < BATCH:
            return total


def _archive_audit(session: Session, cutoff: datetime, archive_dir: Path, now: datetime) -> None:
    """Copy the audit events about to be deleted to a gzip JSON-lines file on the NAS."""
    from sentinel.audit import AuditEvent

    target_dir = archive_dir / "audit"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"audit-{now.date().isoformat()}.jsonl.gz"
    rows = session.scalars(select(AuditEvent).where(AuditEvent.at < cutoff).order_by(AuditEvent.id)).yield_per(BATCH)
    written = 0
    with gzip.open(target, "at", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps({
                "id": r.id,
                "at": r.at.isoformat(),
                "actor": r.actor,
                "action": r.action,
                "target": r.target,
                "detail": r.detail,
            }, default=str) + "\n")
            written += 1
    if written:
        logger.info("Archived %d audit events to %s", written, target)


def purge_old_history(
    session: Session,
    now: datetime,
    retention_days: int,
    audit_retention_days: int,
    archive_dir: Path | None = None,
) -> dict[str, int]:
    """Delete closed history older than the retention settings. Returns rows deleted per table."""
    from sentinel.audit import AuditEvent

    deleted: dict[str, int] = {}
    cutoff = now - timedelta(days=max(retention_days, 7))
    for rule in _rules():
        deleted[rule.table] = _purge(session, rule.model, rule.key, rule.condition(cutoff))

    audit_cutoff = now - timedelta(days=max(audit_retention_days, 30))
    if archive_dir is not None:
        # If the NAS is unreachable the audit rows are kept and the next run tries again.
        try:
            _archive_audit(session, audit_cutoff, Path(archive_dir), now)
        except OSError as exc:
            logger.warning("Audit archive to %s failed, audit purge skipped: %s", archive_dir, exc)
            deleted["audit_events"] = 0
            return deleted
    deleted["audit_events"] = _purge(session, AuditEvent, AuditEvent.id, AuditEvent.at < audit_cutoff)
    return deleted


STUCK_RUN_AFTER = timedelta(hours=2)


def close_stuck_runs(session: Session, now: datetime, after: timedelta = STUCK_RUN_AFTER) -> int:
    """Mark fix runs that have said "running" for too long as failed.

    A fix run happens on a thread of the API process. If that process restarts
    in the middle, nothing ever finishes the run, and the run and its request
    would show "running" for ever. Returns the number of runs closed.
    """
    from sentinel.actions.runner import ActionRunRow
    from sentinel.approvals.requests import RequestRow

    stuck = session.scalars(
        select(ActionRunRow).where(ActionRunRow.state == "running", ActionRunRow.started_at < now - after)
    ).all()
    note = f"No result after {int(after.total_seconds() // 60)} min; the API was probably restarted during the run."
    for run in stuck:
        run.state = "failed"
        run.ended_at = now
        run.output_tail = ((run.output_tail or "") + "\n" + note).strip()
        req = session.get(RequestRow, run.request_id)
        if req is not None and req.state == "running":
            req.state = "failed"
            req.subject = {**(req.subject or {}), "last_run_state": "failed", "output_tail": note}
    if stuck:
        session.commit()
        logger.warning("Closed %d stuck fix runs", len(stuck))
    return len(stuck)
