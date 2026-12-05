from datetime import date, datetime, timezone
import pytest

from sentinel.oncall.rota import RotaError, import_rota, on_call


def test_bad_date_row_reported_by_number():
    csv_data = b"Date,Region,Primary,Secondary,Manager\nnot-a-date,APAC,alice,bob,carol\n"
    with pytest.raises(RotaError) as exc:
        import_rota(csv_data, "csv")
    assert "row 2" in str(exc.value).lower()


def test_on_call_lookup_across_midnight_in_region_zone():
    csv_data = b"Date,Region,Primary,Secondary,Manager\n2026-11-29,Asia/Singapore,alice,bob,carol\n"
    shifts = import_rota(csv_data, "csv")
    # 2026-11-29T17:00Z is 2026-11-30T01:00+08:00 in Singapore
    assert on_call(datetime(2026, 11, 29, 15, 0, tzinfo=timezone.utc), "Asia/Singapore", shifts).primary == "alice"
    assert on_call(datetime(2026, 11, 29, 17, 0, tzinfo=timezone.utc), "Asia/Singapore", shifts) is None
