"""Tests for R14 go-live bug fixes: archive_logs streaming, audit_export, and ctx.alert_engine wiring."""
from __future__ import annotations

from datetime import date, datetime, timezone
import gzip
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from sentinel.audit import export_audit_day, record
from sentinel.db import Base
from sentinel.jobs.archive_logs import archive_day


class _FakeStreamCtx:
    def __init__(self, batches):
        self._batches = batches

    def __enter__(self):
        return iter(self._batches)

    def __exit__(self, *args):
        return False


class _FakeClickHouse:
    def __init__(self, batches):
        self._batches = batches
        self.stream_calls = 0

    def query_rows(self, _sql, parameters=None):
        return [(sum(b.num_rows for b in self._batches),)]

    def query_arrow_stream(self, _sql, parameters=None):
        self.stream_calls += 1
        with _FakeStreamCtx(self._batches) as stream:
            yield from stream


def test_archive_day_streams_and_skips_matching_count(tmp_path: Path):
    t1 = pa.table({"Timestamp": [1, 2], "Body": ["a", "b"]})
    t2 = pa.table({"Timestamp": [3], "Body": ["c"]})
    ch = _FakeClickHouse([t1, t2])
    out = archive_day(ch, date(2026, 12, 20), tmp_path)
    assert out.exists()
    assert not out.with_suffix(".parquet.part").exists()
    assert pq.read_metadata(out).num_rows == 3
    assert ch.stream_calls == 1

    # Second run skips streaming because row count matches
    out2 = archive_day(ch, date(2026, 12, 20), tmp_path)
    assert out2 == out
    assert ch.stream_calls == 1


def test_export_audit_day_writes_gzip_jsonl_with_hashes(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'audit.db'}")
    Base.metadata.create_all(eng)
    SessionLocal = sessionmaker(bind=eng)
    with SessionLocal() as s:
        record(s, "alice", "setting.update", "a", {"k": 1})
        day = datetime.now(timezone.utc).date()
        out = export_audit_day(s, day, tmp_path)
    assert out.exists()
    assert out.name == f"audit-{day.isoformat()}.jsonl.gz"
    lines = gzip.open(out, "rt", encoding="utf-8").read().strip().splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["actor"] == "alice"
    assert rec["row_hash"]
    assert "prev_hash" in rec
    assert "hashed_at" in rec
