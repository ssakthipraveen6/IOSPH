"""Localhost HTTP health and latency check."""
from __future__ import annotations

import time
from typing import Any
import urllib.request


def check_localhost(url: str, timeout: float = 10.0) -> list[dict[str, Any]]:
    t0 = time.monotonic()
    up = 0.0
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if 200 <= resp.status <= 399:
                up = 1.0
    except Exception:
        up = 0.0
    ms = round((time.monotonic() - t0) * 1000.0, 2)
    return [
        {"name": "sentinel_probe_localhost_ms", "value": ms, "labels": {}},
        {"name": "sentinel_probe_localhost_up", "value": up, "labels": {}},
    ]
