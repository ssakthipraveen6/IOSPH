"""NTP offset check using fixed argument lists without a subshell."""
from __future__ import annotations

import os
import re
import subprocess
from typing import Any


def check_ntp(ntp_server: str | None = None, timeout: float = 10.0) -> list[dict[str, Any]]:
    """Clock offset in ms.

    Linux reads chrony's own tracking (whatever servers chrony is set up with).
    Windows asks the site NTP server named in probe.json; with none configured
    nothing is sent (production servers have no internet, so there is no default).
    """
    try:
        if os.name == "nt":
            if not ntp_server:
                return []
            proc = subprocess.run(
                ["w32tm", "/stripchart", f"/computer:{ntp_server}", "/samples:1", "/dataonly"],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            m = re.search(r"([+-]?\d+\.\d+)s", proc.stdout or "")
            if m:
                return [{"name": "sentinel_probe_ntp_offset_ms", "value": float(m.group(1)) * 1000.0, "labels": {}}]
        else:
            proc = subprocess.run(
                ["chronyc", "-c", "tracking"],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            parts = (proc.stdout or "").strip().split(",")
            if len(parts) > 4:
                return [{"name": "sentinel_probe_ntp_offset_ms", "value": float(parts[4]) * 1000.0, "labels": {}}]
    except Exception:
        pass
    return []
