from dataclasses import dataclass
from datetime import datetime, timedelta
import json
from pathlib import Path

from sentinel.health.rollup import Status

BACKUP_TARGETS = ("postgres", "victoria", "clickhouse")


@dataclass
class BackupStatus:
    """Status of a nightly backup target."""

    name: str
    component_id: str
    status: Status
    finished_at: datetime | None
    size_bytes: int
    reason: str | None = None


def check_backups(nas_dir: Path, now: datetime) -> list[BackupStatus]:
    """Read backup-status.json for each target and mark critical if missing, failed, or >26h old."""
    results: list[BackupStatus] = []
    for name in BACKUP_TARGETS:
        cid = f"sentinel/backup-{name}"
        status_file = nas_dir / "backups" / name / "backup-status.json"
        if not status_file.exists():
            results.append(BackupStatus(name, cid, "critical", None, 0, "backup status missing"))
            continue
        try:
            data = json.loads(status_file.read_text(encoding="utf-8"))
            finished_at = datetime.fromisoformat(data["finished_at"].replace("Z", "+00:00"))
            ok = bool(data["ok"])
            size_bytes = int(data.get("size_bytes", 0))
        except Exception as exc:
            results.append(BackupStatus(name, cid, "critical", None, 0, f"invalid status: {exc}"))
            continue

        if not ok:
            results.append(BackupStatus(name, cid, "critical", finished_at, size_bytes, "backup failed"))
        elif (now - finished_at) > timedelta(hours=26):
            results.append(BackupStatus(name, cid, "critical", finished_at, size_bytes, "backup older than 26 hours"))
        else:
            results.append(BackupStatus(name, cid, "healthy", finished_at, size_bytes, None))

    return results
