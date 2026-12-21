"""Nightly backups to the NAS: ``sentinel backup postgres`` and ``sentinel backup victoria``.

Each writes ``<archive_dir>/backups/<name>/backup-status.json``, which the worker's
backup_status job reads (missing, failed or older than 26 h = critical). Passwords are
fetched from CyberArk and passed only in the child process's environment.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Callable
from urllib.parse import urlsplit, urlunsplit

KEEP = {"postgres": 14, "victoria": 7}
# A hung pg_dump or vmbackup (for example a NAS that stops answering) must not
# block the backup job for ever; subprocess.run kills it at the timeout.
TIMEOUT_S = {"postgres": 3 * 3600, "victoria": 6 * 3600}


def _write_status(folder: Path, name: str, ok: bool, size: int, detail: str = "") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    status = {"name": name, "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "ok": ok, "size_bytes": size}
    if detail:
        status["detail"] = detail[-500:]
    (folder / "backup-status.json").write_text(json.dumps(status), encoding="utf-8")


def _prune(folder: Path, pattern: str, keep: int) -> None:
    items = sorted(folder.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in items[keep:]:
        shutil.rmtree(old) if old.is_dir() else old.unlink()


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.exists() else 0


def libpq_args(database_url: str) -> tuple[list[str], dict[str, str]]:
    """SQLAlchemy URL -> pg_dump connection arguments (no password)."""
    from sqlalchemy.engine import make_url

    u = make_url(database_url)
    args = ["-h", u.host or "localhost", "-p", str(u.port or 5432), "-U", u.username or "sentinel", "-d", u.database or "sentinel"]
    env = {}
    if "sslmode" in u.query:
        env["PGSSLMODE"] = str(u.query["sslmode"])
    if "sslrootcert" in u.query:
        env["PGSSLROOTCERT"] = str(u.query["sslrootcert"])
    return args, env


def backup_postgres(settings, get_secret: Callable[[str], str], run=subprocess.run, stamp: str | None = None) -> bool:
    folder = Path(settings.archive_dir) / "backups" / "postgres"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = folder / f"sentinel-{stamp}.dump"
    args, env_extra = libpq_args(settings.database_url)
    env = {**os.environ, **env_extra}
    if settings.database_password_secret:
        env["PGPASSWORD"] = get_secret(settings.database_password_secret)
    try:
        res = run([settings.pg_dump_bin, "-Fc", "-f", str(out), *args], env=env, capture_output=True, text=True,
                  timeout=TIMEOUT_S["postgres"])
    except subprocess.TimeoutExpired:
        _write_status(folder, "postgres", False, 0, f"pg_dump timed out after {TIMEOUT_S['postgres']} s")
        return False
    ok = res.returncode == 0 and out.exists() and out.stat().st_size > 0
    if ok:
        _prune(folder, "sentinel-*.dump", KEEP["postgres"])
    _write_status(folder, "postgres", ok, _size(out), "" if ok else (res.stderr or "pg_dump failed"))
    return ok


def backup_victoria(settings, get_secret: Callable[[str], str], run=subprocess.run, stamp: str | None = None) -> bool:
    """vmbackup of this VM's VictoriaMetrics into backups/victoria/<site>/<stamp>."""
    base = Path(settings.archive_dir) / "backups" / "victoria"
    site_dir = base / settings.site
    site_dir.mkdir(parents=True, exist_ok=True)
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = site_dir / stamp
    nodes = settings.victoria_nodes or [settings.victoria_url]
    node = nodes[1] if settings.site == "site2" and len(nodes) > 1 else nodes[0]
    parts = urlsplit(node.rstrip("/"))
    netloc = parts.netloc
    if settings.victoria_password_secret:
        from urllib.parse import quote

        pw = quote(get_secret(settings.victoria_password_secret), safe="")
        netloc = f"{quote(settings.victoria_user, safe='')}:{pw}@{parts.netloc}"
    create = urlunsplit((parts.scheme, netloc, "/snapshot/create", "", ""))
    delete = urlunsplit((parts.scheme, netloc, "/snapshot/delete", "", ""))
    # Snapshot URLs carry the password, so they go in by env flag, never on the command line.
    env = {**os.environ, "snapshot_createURL": create, "snapshot_deleteURL": delete}
    cmd = [settings.vmbackup_bin, "-envflag.enable", f"-storageDataPath={settings.victoria_data_dir}",
           f"-dst=fs://{dest}"]
    if settings.ca_bundle:
        cmd.append(f"-snapshot.tlsCAFile={settings.ca_bundle}")
    try:
        res = run(cmd, env=env, capture_output=True, text=True, timeout=TIMEOUT_S["victoria"])
    except subprocess.TimeoutExpired:
        _write_status(base, "victoria", False, 0, f"vmbackup timed out after {TIMEOUT_S['victoria']} s")
        return False
    ok = res.returncode == 0
    if ok:
        _prune(site_dir, "2*", KEEP["victoria"])
    _write_status(base, "victoria", ok, _size(dest), "" if ok else (res.stderr or "vmbackup failed").replace(create, "***"))
    return ok
