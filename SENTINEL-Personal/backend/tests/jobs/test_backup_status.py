from datetime import datetime, timedelta, timezone
import json

from sentinel.jobs.backup_status import check_backups


def _write_status(nas_dir, name: str, finished_at: datetime, ok: bool, size_bytes: int = 1024):
    d = nas_dir / "backups" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "backup-status.json").write_text(
        json.dumps(
            {
                "name": name,
                "finished_at": finished_at.isoformat().replace("+00:00", "Z"),
                "ok": ok,
                "size_bytes": size_bytes,
            }
        ),
        encoding="utf-8",
    )


def test_fresh_ok_file_is_healthy(tmp_path):
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    for name in ("postgres", "victoria", "clickhouse"):
        _write_status(tmp_path, name, now - timedelta(hours=2), True)
    statuses = {s.name: s for s in check_backups(tmp_path, now)}
    assert statuses["postgres"].status == "healthy"


def test_27_hour_old_file_is_critical(tmp_path):
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    _write_status(tmp_path, "postgres", now - timedelta(hours=27), True)
    _write_status(tmp_path, "victoria", now - timedelta(hours=1), True)
    _write_status(tmp_path, "clickhouse", now - timedelta(hours=1), True)
    statuses = {s.name: s for s in check_backups(tmp_path, now)}
    assert statuses["postgres"].status == "critical"


def test_ok_false_is_critical(tmp_path):
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    _write_status(tmp_path, "postgres", now - timedelta(hours=1), False)
    statuses = {s.name: s for s in check_backups(tmp_path, now)}
    assert statuses["postgres"].status == "critical"


def test_missing_file_is_critical(tmp_path):
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    statuses = {s.name: s for s in check_backups(tmp_path, now)}
    assert statuses["postgres"].status == "critical"
    assert statuses["victoria"].status == "critical"
    assert statuses["clickhouse"].status == "critical"
