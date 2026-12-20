"""Tests for CLI `sentinel paths --export <file.csv>` (D1.5)."""
from __future__ import annotations

import csv
from pathlib import Path

from sentinel.cli import main


def test_cli_paths_export_writes_csv(tmp_path: Path, monkeypatch):
    out_csv = tmp_path / "fw-paths.csv"
    monkeypatch.setenv("SENTINEL_INVENTORY_DIR", str(Path("../fixtures/inventory-example").resolve()))
    rc = main(["paths", "--export", str(out_csv)])
    assert rc == 0
    assert out_csv.is_file()
    rows = list(csv.reader(out_csv.read_text(encoding="utf-8").splitlines()))
    assert rows[0] == ["id", "from", "to", "host", "port", "protocol", "expect", "source"]
    assert len(rows) >= 1
