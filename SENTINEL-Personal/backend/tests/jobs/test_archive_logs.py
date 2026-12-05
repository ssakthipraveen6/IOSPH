from datetime import date, datetime, timezone
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sentinel.jobs.archive_logs import archive_day


class FakeClickHouse:
    def __init__(self, rows: int = 3):
        self.rows = rows
        self.calls = []

    def query_arrow(self, sql: str, parameters: dict):
        self.calls.append((sql, parameters))
        return pa.table(
            {
                "Timestamp": [datetime(2026, 11, 1, 12, i, tzinfo=timezone.utc) for i in range(self.rows)],
                "SeverityText": ["ERROR"] * self.rows,
                "Body": [f"msg-{i}" for i in range(self.rows)],
            }
        )


def test_archive_writes_parquet_in_dated_path(tmp_path):
    ch = FakeClickHouse(rows=3)
    p = archive_day(ch, date(2026, 11, 1), tmp_path)
    assert p == tmp_path / "logs/2026/11/01.parquet"
    assert pq.read_table(p).num_rows == 3


def test_archive_is_idempotent(tmp_path):
    ch = FakeClickHouse(rows=3)
    p1 = archive_day(ch, date(2026, 11, 1), tmp_path)
    p2 = archive_day(ch, date(2026, 11, 1), tmp_path)
    assert p1 == p2
    assert pq.read_table(p2).num_rows == 3


def test_query_bounds_are_utc_day(tmp_path):
    ch = FakeClickHouse(rows=1)
    archive_day(ch, date(2026, 11, 1), tmp_path)
    _, params = ch.calls[0]
    assert params["start"] == datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    assert params["end"] == datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)
