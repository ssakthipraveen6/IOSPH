"""Prediction jobs must save their results, not compute and discard them."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.db import Base, make_engine
from sentinel.jobs.registry import _anomalies, _baselines, _change_points, _log_patterns
from sentinel.predict.store import BaselineRow, LogPatternRow
from sentinel.stores.logs import LogLine
from sentinel.stores.metrics import Series
from tests.jobs.test_registry import _make_ctx

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


class HistoryMetrics:
    """15 days of a flat signal at 10, then (optionally) a recent jump to 100."""

    def __init__(self, spike: bool = False) -> None:
        self.spike = spike

    def instant(self, expr):
        return []

    def range(self, expr, start, end, step_seconds):
        pts = []
        t = start
        while t <= end:
            v = 10.0
            if self.spike and t >= NOW - timedelta(hours=2):
                v = 100.0
            pts.append((t, v))
            t += timedelta(seconds=step_seconds)
        return [Series(labels={}, points=pts)]


def _ctx_with_db(tmp_path, metrics):
    ctx, written = _make_ctx(tmp_path)
    ctx.metrics = metrics
    ctx.engine = make_engine(f"sqlite:///{tmp_path / 'pred.db'}")
    Base.metadata.create_all(ctx.engine)
    return ctx, written


def test_baselines_job_saves_one_row_per_signal(tmp_path):
    ctx, _ = _ctx_with_db(tmp_path, HistoryMetrics())
    _baselines(ctx)
    with Session(ctx.engine) as s:
        rows = s.scalars(select(BaselineRow)).all()
    assert rows, "baseline rows must be saved"
    assert all(r.app == "jenkins" for r in rows)
    assert rows[0].to_baseline().median[0] == 10.0


def test_anomalies_job_without_baselines_reports_not_configured(tmp_path):
    ctx, written = _ctx_with_db(tmp_path, HistoryMetrics())
    _anomalies(ctx)
    assert any(s.name == "sentinel_job_state" and s.labels["job"] == "anomalies" for s in written)
    assert not any(s.name == "sentinel_anomaly" for s in written)


def test_anomalies_job_fires_after_three_high_windows_using_saved_baseline(tmp_path):
    ctx, written = _ctx_with_db(tmp_path, HistoryMetrics())
    _baselines(ctx)
    ctx.metrics = HistoryMetrics(spike=True)
    for _ in range(3):  # detector state lives in ctx.state between runs
        written.clear()
        _anomalies(ctx)
    fired = [s for s in written if s.name == "sentinel_anomaly" and s.value == 1.0]
    assert fired and "x normal" in (fired[0].reason or "")
    assert any(s.name == "sentinel_anomaly_score" and s.value > 4 for s in written)


def test_change_points_job_writes_detected_points(tmp_path):
    ctx, written = _ctx_with_db(tmp_path, HistoryMetrics(spike=True))
    _change_points(ctx)
    cps = [s for s in written if s.name == "sentinel_change_point"]
    assert cps and all(s.at >= NOW - timedelta(hours=2) for s in cps)


def test_log_patterns_job_saves_templates_and_keeps_miner_between_runs(tmp_path):
    class Logs:
        def search(self, q):
            return [
                LogLine(at=NOW, app=q.app, component="c", host="h", level="error", message=f"Build {i} failed on agent-7", attributes={})
                for i in range(30)
            ]

    ctx, _ = _ctx_with_db(tmp_path, HistoryMetrics())
    ctx.log_store = Logs()
    _log_patterns(ctx)
    miner = ctx.state["pattern_miner"]
    _log_patterns(ctx)
    assert ctx.state["pattern_miner"] is miner
    with Session(ctx.engine) as s:
        rows = s.scalars(select(LogPatternRow)).all()
    assert len(rows) == 1
    assert "failed on agent-7" in rows[0].template
    assert rows[0].first_seen == NOW and rows[0].last_seen == NOW
