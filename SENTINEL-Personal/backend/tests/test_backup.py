import json
from pathlib import Path
from types import SimpleNamespace

from sentinel import backup
from sentinel.config import Settings
from sentinel.jobs.backup_status import check_backups


def test_postgres_backup_writes_status_the_worker_reads(tmp_path):
    seen = {}

    def run(cmd, env, **kw):
        seen["cmd"], seen["env"] = cmd, env
        Path(cmd[cmd.index("-f") + 1]).write_bytes(b"dump")
        return SimpleNamespace(returncode=0, stderr="")

    s = Settings(archive_dir=tmp_path, database_url="postgresql+psycopg://sentinel@pg.corp:5433/sentinel?sslmode=verify-full",
                 database_password_secret="postgres-password", pg_dump_bin="pg_dump")
    assert backup.backup_postgres(s, lambda n: "pgpw", run=run)
    assert seen["cmd"][:3] == ["pg_dump", "-Fc", "-f"] and "pg.corp" in seen["cmd"] and "5433" in seen["cmd"]
    assert "pgpw" not in " ".join(seen["cmd"]) and seen["env"]["PGPASSWORD"] == "pgpw"
    assert seen["env"]["PGSSLMODE"] == "verify-full"
    from datetime import datetime, timezone

    st = {b.name: b for b in check_backups(tmp_path, datetime.now(timezone.utc))}
    assert st["postgres"].status == "healthy"


def test_failed_backup_is_reported(tmp_path):
    s = Settings(archive_dir=tmp_path, database_url="postgresql+psycopg://sentinel@pg/sentinel", pg_dump_bin="pg_dump")
    assert not backup.backup_postgres(s, lambda n: "", run=lambda *a, **k: SimpleNamespace(returncode=1, stderr="no route"))
    data = json.loads((tmp_path / "backups" / "postgres" / "backup-status.json").read_text())
    assert data["ok"] is False and "no route" in data["detail"]


def test_victoria_password_only_in_env(tmp_path):
    seen = {}

    def run(cmd, env, **kw):
        seen["cmd"], seen["env"] = cmd, env
        return SimpleNamespace(returncode=0, stderr="")

    s = Settings(archive_dir=tmp_path, site="site2", victoria_nodes=["https://vm1:8428", "https://vm2:8428"],
                 vmbackup_bin="vmbackup")
    assert backup.backup_victoria(s, lambda n: "p@ss", run=run)
    assert all("p%40ss" not in c and "p@ss" not in c for c in seen["cmd"])
    assert seen["env"]["snapshot_createURL"] == "https://sentinel:p%40ss@vm2:8428/snapshot/create"
    assert json.loads((tmp_path / "backups" / "victoria" / "backup-status.json").read_text())["ok"] is True
