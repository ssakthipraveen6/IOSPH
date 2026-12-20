"""Read-only host service / systemd unit checks (Plan 19 Step 7, stdlib only)."""
from __future__ import annotations

import re
import subprocess
import sys

_WIN_STATE_RE = re.compile(r"STATE\s*:\s*\d+\s+([A-Z_]+)", re.IGNORECASE)


def parse_sc_query_state(output: str) -> str:
    """Return `'running'`, `'stopped'`, or `'unknown'` from Windows `sc query` output."""
    m = _WIN_STATE_RE.search(output or "")
    if not m:
        return "unknown"
    raw = m.group(1).upper()
    if raw == "RUNNING":
        return "running"
    if raw in ("STOPPED", "PAUSED", "START_PENDING", "STOP_PENDING"):
        return "stopped"
    return "unknown"


def parse_systemctl_active(output: str) -> str:
    """Return `'running'`, `'stopped'`, or `'unknown'` from `systemctl is-active` output."""
    val = (output or "").strip().lower()
    if val == "active":
        return "running"
    if val in ("inactive", "failed", "deactivating", "activating"):
        return "stopped"
    return "unknown"


def check_services(services: list[str], *, platform: str | None = None) -> list[dict[str, object]]:
    """Check listed Windows services or Linux systemd units."""
    is_win = (platform or sys.platform).startswith("win")
    out: list[dict[str, object]] = []
    for svc in services:
        if not svc or "FILL" in svc.upper():
            continue
        cmd = ["sc", "query", svc] if is_win else ["systemctl", "is-active", svc]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
            state = parse_sc_query_state(proc.stdout) if is_win else parse_systemctl_active(proc.stdout)
        except (OSError, subprocess.SubprocessError):
            state = "unknown"
        out.append({"service": svc, "state": state, "up": 1 if state == "running" else 0})
    return out
