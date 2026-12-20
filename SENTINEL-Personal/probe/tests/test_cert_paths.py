"""Tests for probe cert_store helpers (D3.1)."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sentinel_probe.checks.cert_store import check_cert_paths, parse_certutil_store


def test_parse_certutil_store_extracts_metadata():
    sample = (
        "================ Certificate 0 ================\n"
        "Subject: CN=sentinel.corp.local\n"
        "Cert Hash(sha1): aa bb cc dd\n"
        " NotAfter: 2027-06-01 12:00\n"
    )
    now = datetime(2026, 12, 21, 0, 0, tzinfo=timezone.utc)
    rows = parse_certutil_store(sample, now=now)
    assert len(rows) == 1
    assert rows[0]["subject"] == "CN=sentinel.corp.local"
    assert rows[0]["thumbprint"] == "aabbccdd"
    assert rows[0]["days_left"] == 162


def test_check_cert_paths_skips_placeholders_and_missing(tmp_path: Path):
    assert check_cert_paths(["FILL-cert.pem", str(tmp_path / "missing.pem")]) == []
