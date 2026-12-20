"""Plan 17 review fix: no rows are lost when a column changes type between batches."""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
import pyarrow.parquet as pq

import sentinel.exceldash.reader as reader
from sentinel.exceldash.store import ExcelDashStore


def _write(path: Path, rows: list[list[object]]) -> None:
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("data")
    ws.append(["name", "val", "when"])
    for r in rows:
        ws.append(r)
    wb.save(path)


def test_numbers_then_text_keeps_every_row(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "_BATCH_SIZE", 100)
    xlsx = tmp_path / "demo-jenkins.xlsx"
    _write(xlsx, [[f"n{i}", i if i < 150 else f"AB-{i}", None] for i in range(250)])

    meta = reader.convert_workbook(xlsx, tmp_path / ".cache" / "demo-jenkins")
    sheet = meta.sheets["data"]
    tbl = pq.read_table(tmp_path / ".cache" / "demo-jenkins" / sheet.parquet_file)

    assert sheet.row_count == 250
    assert tbl.num_rows == 250
    vals = tbl.column("val").to_pylist()
    assert vals[0] == "0" and vals[149] == "149" and vals[150] == "AB-150" and vals[249] == "AB-249"
    assert "val" not in sheet.numeric


def test_int_then_float_widens_without_loss(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "_BATCH_SIZE", 50)
    xlsx = tmp_path / "demo-jenkins.xlsx"
    _write(xlsx, [[f"n{i}", i if i < 120 else i + 0.5, None] for i in range(200)])

    meta = reader.convert_workbook(xlsx, tmp_path / ".cache" / "demo-jenkins")
    sheet = meta.sheets["data"]
    tbl = pq.read_table(tmp_path / ".cache" / "demo-jenkins" / sheet.parquet_file)

    assert tbl.num_rows == 200
    assert tbl.column("val").to_pylist()[:2] == [0.0, 1.0]
    assert tbl.column("val").to_pylist()[-1] == 199.5
    assert "val" in sheet.numeric


def test_upload_in_progress_is_not_an_unknown_file(tmp_path):
    (tmp_path / "demo-jenkins.xlsx.uploading").write_bytes(b"x")
    store = ExcelDashStore(tmp_path)
    store.scan({"demo-jenkins"})
    assert store.unknown_files == []
