"""NAS latency check (stat, list, read, bounded write+delete)."""
from __future__ import annotations

import os
from pathlib import Path
import time
from typing import Any


def check_nas(nas_paths: list[str], write_dir: str | None = None, host: str = "host") -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for idx, p_str in enumerate(nas_paths):
        share_lbl = str(idx)
        p = Path(p_str)
        up = 1.0
        try:
            t0 = time.monotonic()
            os.stat(p)
            stat_ms = round((time.monotonic() - t0) * 1000.0, 2)
            points.append({"name": "sentinel_probe_nas_ms", "value": stat_ms, "labels": {"share": share_lbl, "op": "stat"}})

            t1 = time.monotonic()
            entries = list(os.scandir(p))
            list_ms = round((time.monotonic() - t1) * 1000.0, 2)
            points.append({"name": "sentinel_probe_nas_ms", "value": list_ms, "labels": {"share": share_lbl, "op": "list"}})

            first_file = next((e for e in entries if e.is_file()), None)
            if first_file is not None:
                t2 = time.monotonic()
                with open(first_file.path, "rb") as fh:
                    fh.read(4096)
                read_ms = round((time.monotonic() - t2) * 1000.0, 2)
                points.append({"name": "sentinel_probe_nas_ms", "value": read_ms, "labels": {"share": share_lbl, "op": "read"}})
        except Exception:
            up = 0.0
        points.append({"name": "sentinel_probe_nas_up", "value": up, "labels": {"share": share_lbl}})

    if write_dir:
        probe_file = Path(write_dir) / f".sentinel-probe-{host}"
        t3 = time.monotonic()
        try:
            probe_file.write_bytes(b"sentinel-probe\n" * 64)
            write_ms = round((time.monotonic() - t3) * 1000.0, 2)
            points.append({"name": "sentinel_probe_nas_ms", "value": write_ms, "labels": {"share": "write", "op": "write"}})
        except Exception:
            pass
        finally:
            try:
                if probe_file.exists():
                    probe_file.unlink()
            except Exception:
                pass
    return points
