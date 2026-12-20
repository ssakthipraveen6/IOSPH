"""Tests for probe host_depth helpers (D1.3, D3.2, D3.3)."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sentinel_probe.checks.host_depth import (
    check_tcp_retrans,
    get_boot_time,
    parse_linux_patch_days,
    parse_proc_stat_btime,
    parse_tcp_retrans_pct,
    parse_windows_hotfix_days,
)


def test_parse_tcp_retrans_pct_valid():
    snmp = (
        "Ip: Forwarding DefaultTTL InReceives\n"
        "Ip: 1 64 1000\n"
        "Tcp: RtoAlgorithm RtoMin RtoMax MaxConn ActiveOpens PassiveOpens AttemptFails EstabResets CurrEstab InSegs OutSegs RetransSegs\n"
        "Tcp: 1 200 120000 -1 10 2 1 0 5 500 2000 30\n"
    )
    assert parse_tcp_retrans_pct(snmp) == 1.5


def test_parse_tcp_retrans_pct_zero_and_invalid():
    zero_out = (
        "Tcp: OutSegs RetransSegs\n"
        "Tcp: 0 5\n"
    )
    assert parse_tcp_retrans_pct(zero_out) is None
    assert parse_tcp_retrans_pct("Ip: 1 2\n") is None
    assert parse_tcp_retrans_pct("Tcp: OutSegs RetransSegs\nTcp: abc 5\n") is None
    assert parse_tcp_retrans_pct("") is None


def test_check_tcp_retrans_from_fake_proc(tmp_path: Path):
    snmp_file = tmp_path / "snmp"
    snmp_file.write_text("Tcp: OutSegs RetransSegs\nTcp: 1000 25\n", encoding="utf-8")
    pts = check_tcp_retrans(snmp_file)
    assert pts == [{"name": "sentinel_probe_tcp_retrans_pct", "value": 2.5, "labels": {}}]
    assert check_tcp_retrans(tmp_path / "missing") == []


def test_parse_windows_hotfix_days_json_and_text():
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    json_list = '[{"InstalledOn": "2026-12-01"}, {"InstalledOn": "2026-12-10"}]'
    assert parse_windows_hotfix_days(json_list, now=now) == 10

    single_obj = '{"InstalledOn": {"value": "/Date(1797292800000)/"}}'
    # 1797292800 = 2026-12-15T00:00:00Z
    assert parse_windows_hotfix_days(single_obj, now=now) == 5

    plain_text = (
        "Source        Description      HotFixID      InstalledOn\n"
        "SRV01         Security Update  KB5001234     11/20/2026 12:00:00 AM\n"
        "SRV01         Update           KB5005678     12/12/2026 12:00:00 AM\n"
    )
    assert parse_windows_hotfix_days(plain_text, now=now) == 8
    assert parse_windows_hotfix_days("", now=now) is None
    assert parse_windows_hotfix_days("no dates here", now=now) is None


def test_parse_linux_patch_days():
    now = 1_700_000_000.0
    ten_days_ago = str(int(now - 10 * 86400 - 30))
    assert parse_linux_patch_days(ten_days_ago, now=now) == 10
    assert parse_linux_patch_days(f"  {int(now + 100)} \n", now=now) == 0
    assert parse_linux_patch_days("", now=now) is None
    assert parse_linux_patch_days("not-a-number", now=now) is None
    assert parse_linux_patch_days("-50", now=now) is None


def test_parse_proc_stat_btime_and_get_boot_time():
    stat_text = (
        "cpu  10 20 30 40\n"
        "ctxt 12345\n"
        "btime 1766000000\n"
    )
    assert parse_proc_stat_btime(stat_text) == 1766000000.0
    assert parse_proc_stat_btime("cpu 1 2 3\n") is None

    bt = get_boot_time()
    assert bt is not None
    assert 0 < bt <= time.time() + 5.0
