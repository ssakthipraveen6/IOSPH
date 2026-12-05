"""Mtime-cached store of per-app Excel dashboard workbooks."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
import threading

from sentinel.exceldash.reader import Workbook, WorkbookError, read_workbook

_VALID_FILE_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\.xlsx$")


@dataclass
class Entry:
    app: str
    path: Path
    updated_at: datetime | None
    workbook: Workbook | None
    error: str | None


class ExcelDashStore:
    """Scan a directory of `<app>.xlsx` files, caching by `(mtime_ns, size)`."""

    def __init__(self, directory: Path, extra_dirs: list[Path] | None = None) -> None:
        self.directory = directory
        self.extra_dirs = list(extra_dirs or [])
        self._lock = threading.Lock()
        self._entries: dict[str, Entry] = {}
        self._signatures: dict[str, tuple[int, int]] = {}
        self._unknown_files: list[str] = []

    @property
    def unknown_files(self) -> list[str]:
        with self._lock:
            return list(self._unknown_files)

    def scan(self, known_apps: set[str]) -> dict[str, Entry]:
        """Re-scan `self.directory`, re-reading only files whose mtime or size changed."""
        with self._lock:
            dirs = [d for d in (self.directory, *self.extra_dirs) if d.exists() and d.is_dir()]
            if not dirs:
                self._entries.clear()
                self._signatures.clear()
                self._unknown_files = []
                return {}

            seen_apps: set[str] = set()
            unknown: list[str] = []

            for d in dirs:
                for item in sorted(d.iterdir(), key=lambda p: p.name):
                    name = item.name
                    if name.startswith("~$") or name.startswith(".") or not item.is_file():
                        continue
                    if not _VALID_FILE_RE.match(name):
                        unknown.append(name)
                        continue
                    app_id = item.stem
                    if app_id not in known_apps:
                        unknown.append(name)
                        continue

                    seen_apps.add(app_id)
                    try:
                        st = item.stat()
                        sig = (st.st_mtime_ns, st.st_size)
                        mtime_dt = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
                    except OSError as exc:
                        prev = self._entries.get(app_id)
                        self._entries[app_id] = Entry(
                            app=app_id,
                            path=item,
                            updated_at=prev.updated_at if prev else None,
                            workbook=prev.workbook if prev else None,
                            error=f"cannot read {name}: {exc}",
                        )
                        continue

                    if self._signatures.get(app_id) == sig and app_id in self._entries:
                        continue

                    self._signatures[app_id] = sig
                    try:
                        wb = read_workbook(item)
                        self._entries[app_id] = Entry(
                            app=app_id,
                            path=item,
                            updated_at=mtime_dt,
                            workbook=wb,
                            error=None,
                        )
                    except WorkbookError as exc:
                        prev = self._entries.get(app_id)
                        self._entries[app_id] = Entry(
                            app=app_id,
                            path=item,
                            updated_at=prev.updated_at if prev else None,
                            workbook=prev.workbook if prev else None,
                            error=str(exc),
                        )

            for gone in set(self._entries) - seen_apps:
                self._entries.pop(gone, None)
                self._signatures.pop(gone, None)

            self._unknown_files = unknown
            return dict(self._entries)
