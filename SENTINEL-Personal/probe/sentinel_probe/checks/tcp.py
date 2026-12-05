"""TCP connection state counts."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

_LINUX_TCP_STATES = {
    "01": "ESTABLISHED",
    "02": "SYN_SENT",
    "03": "SYN_RECV",
    "04": "FIN_WAIT1",
    "05": "FIN_WAIT2",
    "06": "TIME_WAIT",
    "07": "CLOSE",
    "08": "CLOSE_WAIT",
    "09": "LAST_ACK",
    "0A": "LISTEN",
    "0B": "CLOSING",
}


def parse_proc_net_tcp(paths: list[Path]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for p in paths:
        if not p.is_file():
            continue
        lines = p.read_text(encoding="utf-8").splitlines()[1:]
        for line in lines:
            parts = line.split()
            if len(parts) < 4:
                continue
            st_name = _LINUX_TCP_STATES.get(parts[3].upper(), "OTHER")
            counts[st_name] = counts.get(st_name, 0) + 1
    return [
        {"name": "sentinel_probe_tcp_connections", "value": float(cnt), "labels": {"state": st}}
        for st, cnt in sorted(counts.items())
    ]


_WINDOWS_STATES = {1: "CLOSE", 2: "LISTEN", 3: "SYN_SENT", 4: "SYN_RECV", 5: "ESTABLISHED", 6: "FIN_WAIT1",
                   7: "FIN_WAIT2", 8: "CLOSE_WAIT", 9: "CLOSING", 10: "LAST_ACK", 11: "TIME_WAIT"}


def count_windows_states(text: str) -> list[dict[str, Any]]:
    """State counts from Get-NetTCPConnection | Select State | ConvertTo-Json."""
    import json

    data = json.loads(text) if text.strip() else []
    if isinstance(data, dict):
        data = [data]
    counts: dict[str, int] = {}
    for row in data:
        st = row.get("State")
        name = _WINDOWS_STATES.get(st, "OTHER") if isinstance(st, int) else str(st).upper()
        name = {"ESTABLISHED": "ESTABLISHED", "LISTEN": "LISTEN", "TIMEWAIT": "TIME_WAIT", "CLOSEWAIT": "CLOSE_WAIT"}.get(name, name)
        counts[name] = counts.get(name, 0) + 1
    return [
        {"name": "sentinel_probe_tcp_connections", "value": float(cnt), "labels": {"state": st}}
        for st, cnt in sorted(counts.items())
    ]


def check_tcp(run=None) -> list[dict[str, Any]]:
    if os.name == "nt":
        import subprocess

        run = run or subprocess.run
        out = run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "Get-NetTCPConnection | Select-Object State | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=20, check=False,
        )
        return count_windows_states(out.stdout or "")
    return parse_proc_net_tcp([Path("/proc/net/tcp"), Path("/proc/net/tcp6")])
