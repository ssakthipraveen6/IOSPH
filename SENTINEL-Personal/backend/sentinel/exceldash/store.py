"""Parquet-cached, background-parsed store of per-app Excel dashboard workbooks."""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from typing import Callable

from sentinel.exceldash.reader import WorkbookError, WorkbookMeta, convert_workbook

_VALID_FILE_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\.(xlsx|csv)$")


@dataclass
class Entry:
    app: str
    path: Path
    cache_dir: Path
    updated_at: datetime | None
    meta: WorkbookMeta | None
    status: str = "ready"  # ready | processing | error
    progress_rows: int = 0
    error: str | None = None


class ExcelDashStore:
    """Scan a directory of `<app>.xlsx` files, caching parsed Parquet slices by `(mtime_ns, size)`."""

    def __init__(
        self,
        directory: Path,
        extra_dirs: list[Path] | None = None,
        *,
        max_rows: int = 5_000_000,
        max_sheets: int = 20,
        max_charts: int = 50,
    ) -> None:
        self.directory = directory
        self.extra_dirs = list(extra_dirs or [])
        self.max_rows = max_rows
        self.max_sheets = max_sheets
        self.max_charts = max_charts
        self._lock = threading.Lock()
        self._entries: dict[str, Entry] = {}
        self._signatures: dict[str, tuple[int, int]] = {}
        self._unknown_files: list[str] = []
        self._inflight: dict[str, Future[None]] = {}
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="exceldash")

    @property
    def unknown_files(self) -> list[str]:
        with self._lock:
            return list(self._unknown_files)

    def _cache_dir_for(self, app_id: str) -> Path:
        return self.directory / ".cache" / app_id

    def _update_progress(self, app_id: str, rows: int) -> None:
        with self._lock:
            entry = self._entries.get(app_id)
            if entry is not None and entry.status == "processing":
                entry.progress_rows = rows

    def _enqueue_scan_convert(self, app_id: str, item: Path, sig: tuple[int, int], mtime_dt: datetime) -> None:
        if app_id in self._inflight and not self._inflight[app_id].done():
            return

        cache_dir = self._cache_dir_for(app_id)

        def _run() -> None:
            try:
                meta = convert_workbook(
                    item,
                    cache_dir,
                    max_rows=self.max_rows,
                    max_sheets=self.max_sheets,
                    max_charts=self.max_charts,
                    source_mtime_ns=sig[0],
                    source_size=sig[1],
                    progress_cb=lambda n: self._update_progress(app_id, n),
                )
                with self._lock:
                    self._signatures[app_id] = sig
                    self._entries[app_id] = Entry(
                        app=app_id,
                        path=item,
                        cache_dir=cache_dir,
                        updated_at=mtime_dt,
                        meta=meta,
                        status="ready",
                        progress_rows=sum(s.row_count for s in meta.sheets.values()),
                        error=None,
                    )
            except WorkbookError as exc:
                with self._lock:
                    prev = self._entries.get(app_id)
                    self._entries[app_id] = Entry(
                        app=app_id,
                        path=item,
                        cache_dir=cache_dir,
                        updated_at=prev.updated_at if prev else None,
                        meta=prev.meta if prev else None,
                        status="error",
                        progress_rows=0,
                        error=str(exc),
                    )
            except Exception as exc:
                with self._lock:
                    prev = self._entries.get(app_id)
                    self._entries[app_id] = Entry(
                        app=app_id,
                        path=item,
                        cache_dir=cache_dir,
                        updated_at=prev.updated_at if prev else None,
                        meta=prev.meta if prev else None,
                        status="error",
                        progress_rows=0,
                        error=f"failed to parse workbook: {exc}",
                    )

        self._inflight[app_id] = self._executor.submit(_run)

    def enqueue_upload(
        self,
        app_id: str,
        uploading_path: Path,
        dest_path: Path,
        on_complete: Callable[[WorkbookMeta], None] | None = None,
    ) -> Entry:
        """Queue background conversion of an uploaded .xlsx.uploading file."""
        cache_dir = self._cache_dir_for(app_id)
        with self._lock:
            prev = self._entries.get(app_id)
            entry = Entry(
                app=app_id,
                path=dest_path,
                cache_dir=cache_dir,
                updated_at=prev.updated_at if prev else None,
                meta=prev.meta if prev else None,
                status="processing",
                progress_rows=0,
                error=None,
            )
            self._entries[app_id] = entry

        def _run() -> None:
            try:
                meta = convert_workbook(
                    uploading_path,
                    cache_dir,
                    max_rows=self.max_rows,
                    max_sheets=self.max_sheets,
                    max_charts=self.max_charts,
                    progress_cb=lambda n: self._update_progress(app_id, n),
                )
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                uploading_path.replace(dest_path)
                st = dest_path.stat()
                sig = (st.st_mtime_ns, st.st_size)
                mtime_dt = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
                meta.source_mtime_ns = sig[0]
                meta.source_size = sig[1]
                meta_file = cache_dir / "meta.json"
                if meta_file.exists():
                    meta_file.write_text(json.dumps(meta.to_dict()), encoding="utf-8")

                with self._lock:
                    self._signatures[app_id] = sig
                    self._entries[app_id] = Entry(
                        app=app_id,
                        path=dest_path,
                        cache_dir=cache_dir,
                        updated_at=mtime_dt,
                        meta=meta,
                        status="ready",
                        progress_rows=sum(s.row_count for s in meta.sheets.values()),
                        error=None,
                    )
                if on_complete is not None:
                    on_complete(meta)
            except Exception as exc:
                uploading_path.unlink(missing_ok=True)
                err_msg = f"Invalid Excel workbook: {exc}" if isinstance(exc, WorkbookError) else str(exc)
                with self._lock:
                    prev_entry = self._entries.get(app_id)
                    self._entries[app_id] = Entry(
                        app=app_id,
                        path=dest_path,
                        cache_dir=cache_dir,
                        updated_at=prev_entry.updated_at if prev_entry else None,
                        meta=prev_entry.meta if prev_entry else None,
                        status="error",
                        progress_rows=0,
                        error=err_msg,
                    )

        with self._lock:
            self._inflight[app_id] = self._executor.submit(_run)
        return entry

    def get_status(self, app_id: str) -> dict[str, object] | None:
        with self._lock:
            entry = self._entries.get(app_id)
            if entry is None:
                return None
            return {
                "app": app_id,
                "status": entry.status,
                "progress_rows": entry.progress_rows,
                "error": entry.error,
            }

    def warmup(self, known_apps: set[str]) -> None:
        """Scan on startup and queue background Parquet builds for any uncached files."""
        self.scan(known_apps)

    def scan(self, known_apps: set[str]) -> dict[str, Entry]:
        """Re-scan `self.directory`, reading only meta.json and queueing background builds if needed."""
        with self._lock:
            dirs = [d for d in (self.directory, *self.extra_dirs) if d.exists() and d.is_dir()]
            if not dirs:
                # Keep entries that are actively processing or recently uploaded
                for k in list(self._entries):
                    if self._entries[k].status != "processing":
                        self._entries.pop(k, None)
                        self._signatures.pop(k, None)
                self._unknown_files = []
                return dict(self._entries)

            seen_apps: set[str] = set()
            unknown: list[str] = []

            for d in dirs:
                for item in sorted(d.iterdir(), key=lambda p: p.name):
                    name = item.name
                    if name.startswith("~$") or name.startswith(".") or not item.is_file():
                        continue
                    if name.endswith(".xlsx.uploading"):
                        # An upload still being converted in the background, not an unknown file.
                        continue
                    if not _VALID_FILE_RE.match(name):
                        unknown.append(name)
                        continue
                    app_id = item.stem
                    if app_id not in known_apps:
                        unknown.append(name)
                        continue

                    seen_apps.add(app_id)
                    existing = self._entries.get(app_id)
                    if existing is not None and existing.status == "processing":
                        continue

                    try:
                        st = item.stat()
                        sig = (st.st_mtime_ns, st.st_size)
                        mtime_dt = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
                    except OSError as exc:
                        self._entries[app_id] = Entry(
                            app=app_id,
                            path=item,
                            cache_dir=self._cache_dir_for(app_id),
                            updated_at=existing.updated_at if existing else None,
                            meta=existing.meta if existing else None,
                            status="error",
                            progress_rows=0,
                            error=f"cannot read {name}: {exc}",
                        )
                        continue

                    if self._signatures.get(app_id) == sig and existing is not None and existing.status in ("ready", "error"):
                        continue

                    cache_dir = self._cache_dir_for(app_id)
                    meta_path = cache_dir / "meta.json"
                    if meta_path.exists():
                        try:
                            meta = WorkbookMeta.from_dict(json.loads(meta_path.read_text(encoding="utf-8")))
                            if (meta.source_mtime_ns, meta.source_size) == sig:
                                self._signatures[app_id] = sig
                                self._entries[app_id] = Entry(
                                    app=app_id,
                                    path=item,
                                    cache_dir=cache_dir,
                                    updated_at=mtime_dt,
                                    meta=meta,
                                    status="ready",
                                    progress_rows=sum(s.row_count for s in meta.sheets.values()),
                                    error=None,
                                )
                                continue
                        except Exception:
                            pass

                    if sig[1] <= 256 * 1024:
                        try:
                            meta = convert_workbook(
                                item,
                                cache_dir,
                                max_rows=self.max_rows,
                                max_sheets=self.max_sheets,
                                max_charts=self.max_charts,
                                source_mtime_ns=sig[0],
                                source_size=sig[1],
                            )
                            self._signatures[app_id] = sig
                            self._entries[app_id] = Entry(
                                app=app_id,
                                path=item,
                                cache_dir=cache_dir,
                                updated_at=mtime_dt,
                                meta=meta,
                                status="ready",
                                progress_rows=sum(s.row_count for s in meta.sheets.values()),
                                error=None,
                            )
                        except WorkbookError as exc:
                            self._signatures[app_id] = sig
                            self._entries[app_id] = Entry(
                                app=app_id,
                                path=item,
                                cache_dir=cache_dir,
                                updated_at=existing.updated_at if existing else None,
                                meta=existing.meta if existing else None,
                                status="error",
                                progress_rows=0,
                                error=str(exc),
                            )
                        continue

                    self._entries[app_id] = Entry(
                        app=app_id,
                        path=item,
                        cache_dir=cache_dir,
                        updated_at=existing.updated_at if existing else None,
                        meta=existing.meta if existing else None,
                        status="processing",
                        progress_rows=0,
                        error=existing.error if existing else None,
                    )
                    self._enqueue_scan_convert(app_id, item, sig, mtime_dt)

            for gone in set(self._entries) - seen_apps:
                if self._entries[gone].status in ("processing", "error"):
                    continue
                self._entries.pop(gone, None)
                self._signatures.pop(gone, None)

            self._unknown_files = unknown
            return dict(self._entries)
