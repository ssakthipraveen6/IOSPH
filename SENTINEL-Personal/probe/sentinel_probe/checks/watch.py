"""Watched file change detector (size, mtime, SHA-256 only; never reads file contents into logs)."""
from __future__ import annotations

import glob
import hashlib
import json
from pathlib import Path
from typing import Any

MAX_WATCH_FILES = 5000


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def scan_watched_files(patterns: list[str], state_file: Path) -> list[dict[str, Any]]:
    prev: dict[str, dict[str, Any]] = {}
    if state_file.is_file():
        try:
            prev = json.loads(state_file.read_text(encoding="utf-8"))
        except Exception:
            prev = {}

    curr: dict[str, dict[str, Any]] = {}
    matched_paths: list[Path] = []
    for pat in patterns:
        for p_str in glob.glob(pat, recursive=True):
            p = Path(p_str)
            if p.is_file():
                matched_paths.append(p)
                if len(matched_paths) >= MAX_WATCH_FILES:
                    break
        if len(matched_paths) >= MAX_WATCH_FILES:
            break

    events: list[dict[str, Any]] = []
    for p in matched_paths:
        key = str(p)
        st = p.stat()
        old = prev.get(key)
        if old is not None and old.get("size") == st.st_size and old.get("mtime") == st.st_mtime:
            curr[key] = old
            continue
        sha = _sha256_file(p)
        curr[key] = {"size": st.st_size, "mtime": st.st_mtime, "sha256": sha}
        if old is None:
            events.append({"event.name": "file_changed", "file.path": key, "change": "added", "sha256_before": "", "sha256_after": sha})
        elif old.get("sha256") != sha:
            events.append({"event.name": "file_changed", "file.path": key, "change": "modified", "sha256_before": old.get("sha256", ""), "sha256_after": sha})

    for key, old in prev.items():
        if key not in curr:
            events.append({"event.name": "file_changed", "file.path": key, "change": "removed", "sha256_before": old.get("sha256", ""), "sha256_after": ""})

    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(curr), encoding="utf-8")
    return events
