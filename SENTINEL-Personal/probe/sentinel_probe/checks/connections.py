"""Established TCP connections of this host, for dependency discovery.

Each row is one (peer address, peer port, direction) with how many connections exist.
"server" means a client connected to a port this host listens on; "client" means this
host opened the connection. The SENTINEL API turns rows into ``connects_to`` links.
"""
from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
import subprocess
from typing import Any, Iterable

DEFAULT_IGNORE_PORTS = (22, 3389, 5985, 5986, 4317, 4318)
MAX_ROWS = 500


def _hex_addr(field: str) -> tuple[str, int]:
    """Decode an address from /proc/net/tcp{,6}: 'AABBCCDD:PORT' (little-endian words)."""
    addr_hex, port_hex = field.split(":")
    raw = bytes.fromhex(addr_hex)
    if len(raw) == 4:
        ip = ipaddress.IPv4Address(raw[::-1])
    else:
        words = b"".join(raw[i:i + 4][::-1] for i in range(0, 16, 4))
        ip6 = ipaddress.IPv6Address(words)
        ip = ip6.ipv4_mapped or ip6
    return str(ip), int(port_hex, 16)


def parse_proc_net(paths: Iterable[Path]) -> tuple[list[tuple[str, int, str, int]], set[int]]:
    """(established (local ip, local port, remote ip, remote port), listening ports)."""
    established: list[tuple[str, int, str, int]] = []
    listening: set[int] = set()
    for p in paths:
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8").splitlines()[1:]:
            parts = line.split()
            if len(parts) < 4:
                continue
            state = parts[3].upper()
            try:
                lip, lport = _hex_addr(parts[1])
                rip, rport = _hex_addr(parts[2])
            except ValueError:
                continue
            if state == "0A":
                listening.add(lport)
            elif state == "01":
                established.append((lip, lport, rip, rport))
    return established, listening


def parse_windows_json(text: str) -> tuple[list[tuple[str, int, str, int]], set[int]]:
    """Rows from Get-NetTCPConnection | ConvertTo-Json (one object or a list)."""
    data = json.loads(text) if text.strip() else []
    if isinstance(data, dict):
        data = [data]
    established: list[tuple[str, int, str, int]] = []
    listening: set[int] = set()
    for row in data:
        state = row.get("State")
        # Get-NetTCPConnection serialises State as a number (2 = Listen, 5 = Established) or a name.
        state_name = {2: "Listen", 5: "Established"}.get(state, state) if isinstance(state, int) else str(state)
        try:
            lport = int(row.get("LocalPort"))
            rport = int(row.get("RemotePort") or 0)
        except (TypeError, ValueError):
            continue
        if state_name == "Listen":
            listening.add(lport)
        elif state_name == "Established":
            established.append((str(row.get("LocalAddress", "")), lport, str(row.get("RemoteAddress", "")), rport))
    return established, listening


def _skip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return addr.is_loopback or addr.is_unspecified or addr.is_link_local


def aggregate(
    established: list[tuple[str, int, str, int]],
    listening: set[int],
    ignore_ports: Iterable[int] = DEFAULT_IGNORE_PORTS,
    ignore_ips: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Group connections by peer and service port. Busiest first, at most MAX_ROWS."""
    ignore_p = set(ignore_ports)
    ignore_i = set(ignore_ips)
    counts: dict[tuple[str, int, str], int] = {}
    for _lip, lport, rip, rport in established:
        if _skip(rip) or rip in ignore_i:
            continue
        if lport in listening:  # someone connected to us: the service port is ours
            key = (rip, lport, "server")
        else:  # we connected out: the service port is theirs
            key = (rip, rport, "client")
        if key[1] in ignore_p:
            continue
        counts[key] = counts.get(key, 0) + 1
    rows = [{"peer": ip, "port": port, "direction": d, "count": n} for (ip, port, d), n in counts.items()]
    rows.sort(key=lambda r: (-r["count"], r["peer"], r["port"]))
    return rows[:MAX_ROWS]


def collect_connections(ignore_ports: Iterable[int] = DEFAULT_IGNORE_PORTS, ignore_ips: Iterable[str] = (), run=subprocess.run) -> list[dict[str, Any]]:
    if os.name == "nt":
        cmd = [
            "powershell", "-NoProfile", "-NonInteractive", "-Command",
            "Get-NetTCPConnection -State Established,Listen | "
            "Select-Object LocalAddress,LocalPort,RemoteAddress,RemotePort,State | ConvertTo-Json -Compress",
        ]
        out = run(cmd, capture_output=True, text=True, timeout=20, check=False)
        established, listening = parse_windows_json(out.stdout or "")
    else:
        established, listening = parse_proc_net([Path("/proc/net/tcp"), Path("/proc/net/tcp6")])
    return aggregate(established, listening, ignore_ports, ignore_ips)
