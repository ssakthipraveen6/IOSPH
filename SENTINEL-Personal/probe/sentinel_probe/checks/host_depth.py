"""Host depth checks: TCP retransmission ratio, patch age, and boot time (stdlib only)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from typing import Any

_MS_DATE_RE = re.compile(r"/Date\((-?\d+)\)/")
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_US_DATE_RE = re.compile(r"\b(\d{1,2}/\d{1,2}/\d{4})\b")


def parse_tcp_retrans_pct(snmp_text: str) -> float | None:
    """Return TCP RetransSegs / OutSegs percentage from Linux ``/proc/net/snmp`` text."""
    lines = snmp_text.splitlines()
    for i in range(len(lines) - 1):
        header_line = lines[i].strip()
        value_line = lines[i + 1].strip()
        if not (header_line.startswith("Tcp:") and value_line.startswith("Tcp:")):
            continue
        headers = header_line.split()[1:]
        values = value_line.split()[1:]
        if len(headers) != len(values):
            continue
        if "OutSegs" not in headers or "RetransSegs" not in headers:
            continue
        try:
            out_segs = float(values[headers.index("OutSegs")])
            retrans_segs = float(values[headers.index("RetransSegs")])
        except ValueError:
            return None
        if out_segs <= 0:
            return None
        return round((retrans_segs / out_segs) * 100.0, 4)
    return None


def _coerce_now_dt(now: datetime | float | int | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, (int, float)):
        return datetime.fromtimestamp(float(now), tz=timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _parse_single_date(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("DateTime", "value", "InstalledOn"):
            if key in value:
                parsed = _parse_single_date(value[key])
                if parsed is not None:
                    return parsed
        return None
    text = str(value).strip()
    if not text:
        return None
    m_ms = _MS_DATE_RE.search(text)
    if m_ms:
        try:
            return datetime.fromtimestamp(int(m_ms.group(1)) / 1000.0, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return None
    m_iso = _ISO_DATE_RE.search(text)
    if m_iso:
        try:
            return datetime.strptime(m_iso.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    m_us = _US_DATE_RE.search(text)
    if m_us:
        try:
            return datetime.strptime(m_us.group(1), "%m/%d/%Y").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    for fmt in ("%A, %B %d, %Y %I:%M:%S %p", "%B %d, %Y %I:%M:%S %p", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def parse_windows_hotfix_days(output: str, now: datetime | float | int | None = None) -> int | None:
    """Return days since the most recent Windows hotfix from JSON or text ``Get-HotFix`` output."""
    text = (output or "").strip()
    if not text:
        return None
    dates: list[datetime] = []
    if text.startswith("{") or text.startswith("["):
        try:
            data = json.loads(text)
            rows = data if isinstance(data, list) else [data]
            for row in rows:
                if isinstance(row, dict):
                    dt = _parse_single_date(row.get("InstalledOn"))
                    if dt is not None:
                        dates.append(dt)
        except (ValueError, TypeError):
            pass
    if not dates:
        for line in text.splitlines():
            dt = _parse_single_date(line)
            if dt is not None:
                dates.append(dt)
    if not dates:
        return None
    latest = max(dates)
    now_dt = _coerce_now_dt(now)
    return max(0, int((now_dt - latest).total_seconds() // 86400))


def parse_linux_patch_days(epoch_seconds_str: str, now: datetime | float | int | None = None) -> int | None:
    """Return days since the given Linux patch timestamp (epoch seconds string)."""
    raw = (epoch_seconds_str or "").strip()
    if not raw:
        return None
    try:
        patch_ts = float(raw)
    except ValueError:
        return None
    if patch_ts < 0:
        return None
    if now is None:
        now_ts = time.time()
    elif isinstance(now, datetime):
        now_ts = _coerce_now_dt(now).timestamp()
    else:
        now_ts = float(now)
    return max(0, int((now_ts - patch_ts) // 86400))


def parse_proc_stat_btime(stat_text: str) -> float | None:
    """Parse ``btime`` epoch seconds from Linux ``/proc/stat`` text."""
    for line in stat_text.splitlines():
        if line.startswith("btime "):
            parts = line.split()
            if len(parts) >= 2:
                try:
                    return float(parts[1])
                except ValueError:
                    return None
    return None


def get_boot_time() -> float | None:
    """Return host boot time as Unix epoch seconds (Linux ``/proc/stat``, Windows fallback)."""
    stat_path = Path("/proc/stat")
    if stat_path.is_file():
        try:
            return parse_proc_stat_btime(stat_path.read_text(encoding="utf-8"))
        except OSError:
            return None
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            kernel32.GetTickCount64.restype = ctypes.c_uint64
            uptime_s = kernel32.GetTickCount64() / 1000.0
            return round(time.time() - uptime_s, 3)
        except Exception:
            return None
    return None


def check_boot_time() -> list[dict[str, Any]]:
    bt = get_boot_time()
    if bt is None:
        return []
    return [{"name": "sentinel_probe_boot_time_seconds", "value": float(bt), "labels": {}}]


def check_tcp_retrans(snmp_path: Path | None = None) -> list[dict[str, Any]]:
    path = snmp_path if snmp_path is not None else Path("/proc/net/snmp")
    if not path.is_file():
        return []
    try:
        pct = parse_tcp_retrans_pct(path.read_text(encoding="utf-8"))
    except OSError:
        return []
    if pct is None:
        return []
    return [{"name": "sentinel_probe_tcp_retrans_pct", "value": float(pct), "labels": {}}]
