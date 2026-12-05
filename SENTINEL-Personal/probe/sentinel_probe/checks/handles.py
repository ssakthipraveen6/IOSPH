"""Open file handles check."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any


def parse_file_nr(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    parts = path.read_text(encoding="utf-8").strip().split()
    if len(parts) < 3:
        return []
    return [
        {"name": "sentinel_probe_open_files", "value": float(parts[0]), "labels": {}},
        {"name": "sentinel_probe_open_files_max", "value": float(parts[2]), "labels": {}},
    ]


def check_handles() -> list[dict[str, Any]]:
    if os.name == "nt":
        try:
            import ctypes
            import ctypes.wintypes as wt

            class PERFORMANCE_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("cb", wt.DWORD),
                    ("CommitTotal", ctypes.c_size_t),
                    ("CommitLimit", ctypes.c_size_t),
                    ("CommitPeak", ctypes.c_size_t),
                    ("PhysicalTotal", ctypes.c_size_t),
                    ("PhysicalAvailable", ctypes.c_size_t),
                    ("SystemCache", ctypes.c_size_t),
                    ("KernelTotal", ctypes.c_size_t),
                    ("KernelPaged", ctypes.c_size_t),
                    ("KernelNonpaged", ctypes.c_size_t),
                    ("PageSize", ctypes.c_size_t),
                    ("HandleCount", wt.DWORD),
                    ("ProcessCount", wt.DWORD),
                    ("ThreadCount", wt.DWORD),
                ]

            pi = PERFORMANCE_INFORMATION()
            pi.cb = ctypes.sizeof(pi)
            if ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(pi), pi.cb):
                return [{"name": "sentinel_probe_open_files", "value": float(pi.HandleCount), "labels": {}}]
        except Exception:
            pass
        return []
    return parse_file_nr(Path("/proc/sys/fs/file-nr"))
