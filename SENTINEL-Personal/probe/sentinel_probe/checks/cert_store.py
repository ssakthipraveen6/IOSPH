"""Read-only Windows certificate store (`certutil -store My`) metadata parser (Plan 19 Step 7).

Reads only Subject, Thumbprint (Cert Hash), and NotAfter — never accesses private keys.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import ssl
import subprocess
import sys

_NOT_AFTER_RE = re.compile(r"^\s*NotAfter:\s*(.+)$", re.IGNORECASE)
_SUBJECT_RE = re.compile(r"^\s*Subject:\s*(.+)$", re.IGNORECASE)
_HASH_RE = re.compile(r"^\s*Cert Hash\(sha1\):\s*([0-9a-fA-F ]+)$", re.IGNORECASE)


def parse_certutil_store(output: str, *, now: datetime | None = None) -> list[dict[str, object]]:
    """Parse `certutil -store My` output into `[{subject, thumbprint, not_after, days_left}]`."""
    ref = now or datetime.now(timezone.utc)
    blocks = re.split(r"={5,}\s*Certificate\s+\d+\s*={5,}", output or "")
    out: list[dict[str, object]] = []
    for block in blocks:
        subject = ""
        thumb = ""
        not_after_raw = ""
        for line in block.splitlines():
            ms = _SUBJECT_RE.match(line)
            if ms:
                subject = ms.group(1).strip()
            mh = _HASH_RE.match(line)
            if mh:
                thumb = mh.group(1).replace(" ", "").lower()
            mna = _NOT_AFTER_RE.match(line)
            if mna:
                not_after_raw = mna.group(1).strip()
        if not not_after_raw:
            continue
        parsed: datetime | None = None
        for fmt in ("%d/%m/%Y %H:%M", "%m/%d/%Y %I:%M %p", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
            try:
                parsed = datetime.strptime(not_after_raw, fmt).replace(tzinfo=timezone.utc)
                break
            except ValueError:
                continue
        if parsed is None:
            continue
        days_left = int((parsed - ref).total_seconds() // 86400)
        out.append(
            {
                "subject": subject,
                "thumbprint": thumb,
                "not_after": parsed.isoformat().replace("+00:00", "Z"),
                "days_left": days_left,
            }
        )
    return out


def check_cert_store_windows(*, now: datetime | None = None) -> list[dict[str, object]]:
    """Read metadata from Windows LocalMachine My certificate store (no private keys)."""
    if not sys.platform.startswith("win"):
        return []
    try:
        proc = subprocess.run(["certutil", "-store", "My"], capture_output=True, text=True, timeout=10, check=False)
        if proc.returncode != 0:
            return []
        return parse_certutil_store(proc.stdout, now=now)
    except (OSError, subprocess.SubprocessError):
        return []


def check_cert_paths(paths: list[str], *, now: datetime | None = None) -> list[dict[str, object]]:
    """Read NotAfter / days_left from local PEM certificate files using stdlib ssl only."""
    ref = now or datetime.now(timezone.utc)
    out: list[dict[str, object]] = []
    decode = getattr(ssl._ssl, "_test_decode_cert", None)
    for raw in paths:
        if not raw or "FILL" in raw.upper():
            continue
        p = Path(raw)
        if not p.is_file() or decode is None:
            continue
        try:
            info = decode(str(p)) or {}
            na_str = info.get("notAfter")
            if not na_str:
                continue
            na_ts = ssl.cert_time_to_seconds(na_str)
            na_dt = datetime.fromtimestamp(na_ts, tz=timezone.utc)
            days_left = int((na_dt - ref).total_seconds() // 86400)
            out.append({"path": raw, "not_after": na_dt.isoformat().replace("+00:00", "Z"), "days_left": days_left})
        except (OSError, ValueError, ssl.SSLError):
            continue
    return out
