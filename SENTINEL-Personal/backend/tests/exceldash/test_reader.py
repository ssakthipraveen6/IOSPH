from datetime import date, datetime, timezone
import pytest

from sentinel.exceldash.reader import WorkbookError, read_workbook
from tests.exceldash.conftest import make_workbook


def test_reads_headers_and_rows(tmp_path):
    path = make_workbook(
        tmp_path,
        "jenkins.xlsx",
        {"Builds": [["day", "passed", "failed"], [date(2026, 12, 1), 40, 2]]},
    )
    wb = read_workbook(path)
    sheet = wb.sheets["Builds"]
    assert sheet.headers == ["day", "passed", "failed"]
    assert sheet.rows[0]["failed"] == 2
    assert "failed" in sheet.numeric
    assert "day" in sheet.dates


def test_blank_and_duplicate_headers(tmp_path):
    path = make_workbook(
        tmp_path,
        "dup.xlsx",
        {"Data": [["a", "", "a"], [1, 2, 3]]},
    )
    wb = read_workbook(path)
    assert wb.sheets["Data"].headers == ["a", "column_2", "a_2"]


def test_iso_text_dates_become_dates_other_text_stays_label(tmp_path):
    path = make_workbook(
        tmp_path,
        "dates.xlsx",
        {"Mix": [["iso", "slash", "val"], ["2026-12-01", "01/12/2026", 10]]},
    )
    wb = read_workbook(path)
    sheet = wb.sheets["Mix"]
    assert sheet.rows[0]["iso"] == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert "iso" in sheet.dates
    assert sheet.rows[0]["slash"] == "01/12/2026"
    assert "slash" not in sheet.dates


def test_formula_without_saved_value_is_empty_with_warning(tmp_path):
    path = make_workbook(
        tmp_path,
        "formula.xlsx",
        {"Builds": [["job", "total"], ["api", "=1+2"]]},
    )
    wb = read_workbook(path)
    assert wb.sheets["Builds"].rows[0]["total"] is None
    assert "formula without saved value in Builds!B2" in wb.warnings


def test_charts_sheet_parsed_and_defaults_added(tmp_path):
    path = make_workbook(
        tmp_path,
        "charts.xlsx",
        {
            "_charts": [
                ["chart", "title", "sheet", "type", "x", "y", "sort_by", "sort_dir", "top_n", "unit"],
                ["top-failed", "Most failed", "Jobs", "bar", "job", "failed", "failed", "desc", 10, "builds"],
            ],
            "Jobs": [["job", "failed", "passed"], ["deploy-api", 12, 30]],
            "Latency": [["day", "p95"], [date(2026, 12, 1), 120]],
        },
    )
    wb = read_workbook(path)
    assert len(wb.charts) == 2
    assert wb.charts[0].chart == "top-failed"
    assert wb.charts[0].top_n == 10
    assert wb.charts[0].unit == "builds"
    assert wb.charts[1].chart == "latency"
    assert wb.charts[1].type is None
    assert wb.charts[1].sort_by is None


def test_bad_charts_rows_are_warnings_not_crashes(tmp_path):
    path = make_workbook(
        tmp_path,
        "bad_charts.xlsx",
        {
            "_charts": [
                ["chart", "title", "sheet", "type", "x", "y", "sort_by", "sort_dir", "top_n", "unit"],
                ["c1", "Missing sheet", "Nope", "bar", "x", "y", "", "desc", 5, ""],
                ["c2", "Bad type", "Jobs", "radar", "job", "failed", "", "desc", 5, ""],
                ["c3", "Bad top_n", "Jobs", "bar", "job", "failed", "", "desc", 0, ""],
            ],
            "Jobs": [["job", "failed"], ["a", 1]],
        },
    )
    wb = read_workbook(path)
    assert len(wb.warnings) >= 3
    assert any("row 2" in w.lower() for w in wb.warnings)
    assert any("row 3" in w.lower() for w in wb.warnings)
    assert any("row 4" in w.lower() for w in wb.warnings)
    # Only the default chart for Jobs remains because c1/c2/c3 were skipped
    assert [c.chart for c in wb.charts] == ["jobs"]


def test_limits(tmp_path):
    path = make_workbook(
        tmp_path,
        "limits.xlsx",
        {"Data": [["a"], [1], [2], [3]]},
    )
    with pytest.raises(WorkbookError, match="over 100 bytes"):
        read_workbook(path, max_bytes=100)
    with pytest.raises(WorkbookError, match="over 2 rows"):
        read_workbook(path, max_rows=2)


def test_xlsm_and_broken_file_refused(tmp_path):
    xlsm = tmp_path / "macro.xlsm"
    xlsm.write_bytes(b"not used")
    with pytest.raises(WorkbookError, match="only .xlsx files are read"):
        read_workbook(xlsm)

    broken = tmp_path / "broken.xlsx"
    broken.write_bytes(b"not a valid zip or xlsx")
    with pytest.raises(WorkbookError, match=r"^cannot read"):
        read_workbook(broken)
