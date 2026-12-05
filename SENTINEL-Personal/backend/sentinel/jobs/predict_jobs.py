"""Prediction jobs: baselines, anomalies, change points and log patterns."""
from datetime import timedelta
import logging

from sentinel.packs.base import pack_for
from sentinel.predict.anomaly import AnomalyDetector
from sentinel.predict.baseline import NotEnoughHistory, change_points, fit_baseline, score
from sentinel.predict.log_patterns import PatternMiner
from sentinel.predict.store import BaselineRow, LogPatternRow, baseline_id, pattern_id
from sentinel.stores.logs import LogQuery
from sentinel.stores.metrics import Sample, StoreUnavailable
from sentinel.worker import JobContext

from sentinel.jobs.common import _ctx_switches, _mark_not_configured, _tag_comp  # noqa: F401

logger = logging.getLogger(__name__)


def _pred_signals(ctx: JobContext):
    sw = _ctx_switches(ctx)
    for app_id, app in ctx.inventory_store.current.apps.items():
        if not app.enabled or not sw.is_on("app", app_id):
            continue
        for sig_name, expr in pack_for(app.pack or app_id).signals(app).items():
            if not sw.is_on("signal", f"{app_id}/{sig_name}"):
                continue
            yield app_id, sig_name, expr

def _baselines(ctx: JobContext) -> None:
    """Fit a 14-day hour-of-week baseline per app signal and save it."""
    if ctx.metrics is None or ctx.engine is None:
        _mark_not_configured(ctx, "baselines")
        return
    from sqlalchemy.orm import Session


    with Session(ctx.engine) as s:
        for app_id, sig_name, expr in _pred_signals(ctx):
            try:
                series = ctx.metrics.range(expr, ctx.now - timedelta(days=14), ctx.now, 300)
                if not series or not series[0].points:
                    continue
                bl = fit_baseline(series[0].points)
            except (StoreUnavailable, NotEnoughHistory):
                continue
            bid = baseline_id(app_id, sig_name)
            row = s.get(BaselineRow, bid)
            median = {str(k): v for k, v in bl.median.items()}
            mad = {str(k): v for k, v in bl.mad.items()}
            if row is None:
                s.add(BaselineRow(id=bid, app=app_id, signal=sig_name, median=median, mad=mad, updated_at=ctx.now))
            else:
                row.median, row.mad, row.updated_at = median, mad, ctx.now
        s.commit()

def _anomalies(ctx: JobContext) -> None:
    """Score the latest value of each signal against its saved baseline."""
    if ctx.metrics is None or ctx.engine is None:
        _mark_not_configured(ctx, "anomalies")
        return
    from sqlalchemy import select
    from sqlalchemy.orm import Session


    detector: AnomalyDetector = ctx.state.setdefault("anomaly_detector", AnomalyDetector())
    with Session(ctx.engine) as s:
        baselines = {(r.app, r.signal): r.to_baseline() for r in s.scalars(select(BaselineRow)).all()}
    if not baselines:
        # Nothing fitted yet (needs 14 days of history): say so instead of showing "normal".
        _mark_not_configured(ctx, "anomalies")
        return

    samples: list[Sample] = []
    for app_id, sig_name, expr in _pred_signals(ctx):
        bl = baselines.get((app_id, sig_name))
        if bl is None:
            continue
        try:
            series = ctx.metrics.range(expr, ctx.now - timedelta(minutes=10), ctx.now, 300)
        except StoreUnavailable:
            continue
        if not series or not series[0].points:
            continue
        at, value = series[0].points[-1]
        hit = detector.check(app_id, sig_name, bl, at, value)
        labels = {"sentinel_app": app_id, "signal": sig_name}
        samples.append(Sample(labels=dict(labels), value=score(bl, at, value), at=ctx.now, name="sentinel_anomaly_score"))
        samples.append(
            Sample(
                labels=dict(labels),
                value=1.0 if hit else 0.0,
                at=ctx.now,
                name="sentinel_anomaly",
                reason=hit.message if hit else None,
            )
        )
        if hit:
            logger.warning("Anomaly %s/%s: %s", app_id, sig_name, hit.message)
    if samples:
        ctx.writer.write(samples)

def _change_points(ctx: JobContext) -> None:
    """Detect step shifts over the last day and record them as metric points."""
    if ctx.metrics is None:
        _mark_not_configured(ctx, "change_points")
        return
    samples: list[Sample] = []
    for app_id, sig_name, expr in _pred_signals(ctx):
        try:
            series = ctx.metrics.range(expr, ctx.now - timedelta(days=1), ctx.now, 300)
        except StoreUnavailable:
            continue
        if not series or not series[0].points:
            continue
        for at in change_points(series[0].points):
            samples.append(
                Sample(
                    labels={"sentinel_app": app_id, "signal": sig_name},
                    value=1.0,
                    at=at,
                    name="sentinel_change_point",
                )
            )
    if samples:
        ctx.writer.write(samples)

def _log_patterns(ctx: JobContext) -> None:
    """Mine log templates per app, keeping miner state between runs, and save findings."""
    if ctx.log_store is None or ctx.engine is None:
        _mark_not_configured(ctx, "log_patterns")
        return
    from sqlalchemy import select
    from sqlalchemy.orm import Session


    miner: PatternMiner = ctx.state.setdefault("pattern_miner", PatternMiner())
    sw = _ctx_switches(ctx)
    with Session(ctx.engine) as s:
        for app_id, app in ctx.inventory_store.current.apps.items():
            if not app.enabled or not sw.is_on("app", app_id):
                continue
            try:
                lines = ctx.log_store.search(
                    LogQuery(start=ctx.now - timedelta(minutes=10), end=ctx.now, app=app_id, limit=5000)
                )
            except StoreUnavailable:
                continue
            existing = {r.template: r for r in s.scalars(select(LogPatternRow).where(LogPatternRow.app == app_id))}
            baselines = {t: r.baseline_10m for t, r in existing.items()}
            for f in miner.mine(app_id, [l.message for l in lines], ctx.now, baselines=baselines):
                row = existing.get(f.template)
                if row is None:
                    s.add(
                        LogPatternRow(
                            id=pattern_id(app_id, f.template),
                            app=app_id,
                            template=f.template,
                            first_seen=f.first_seen,
                            last_seen=ctx.now,
                            count_10m=f.count_10m,
                            baseline_10m=float(f.count_10m),
                            flag=f.flag,
                        )
                    )
                else:
                    # Slow moving average of 10-minute counts is the baseline for "surging".
                    row.baseline_10m = round(0.9 * row.baseline_10m + 0.1 * f.count_10m, 3)
                    row.count_10m = f.count_10m
                    row.last_seen = ctx.now
                    row.flag = f.flag
        s.commit()
