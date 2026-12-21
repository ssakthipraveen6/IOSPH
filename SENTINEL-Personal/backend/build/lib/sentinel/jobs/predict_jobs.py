"""Prediction jobs: baselines, anomalies, creep, change points and log patterns."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import logging
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.alerts.engine import DetectedItem
from sentinel.inventory.anomaly_config import AnomalyConfig
from sentinel.inventory.loader import Inventory
from sentinel.jobs.common import _ctx_switches, _mark_not_configured, _tag_comp  # noqa: F401
from sentinel.predict.baseline import NotEnoughHistory, fit_baseline
from sentinel.predict.detectors import Finding, agreement, cold_start, creep, shift, silence, spike
from sentinel.predict.log_patterns import PatternMiner
from sentinel.predict.signals import SignalSpec, catalogue
from sentinel.predict.store import (
    AnomalyRow,
    BaselineRow,
    LogPatternRow,
    anomaly_id,
    baseline_id,
    pattern_id,
)
from sentinel.stores.logs import LogQuery
from sentinel.stores.metrics import Sample, StoreUnavailable
from sentinel.worker import JobContext

logger = logging.getLogger(__name__)

_CONF_RANK = {"low": 1, "medium": 2, "high": 3}


def _entity_name(spec: SignalSpec, labels: dict[str, str]) -> str:
    return (
        labels.get(spec.entity_label)
        or labels.get("host")
        or labels.get("host_name")
        or labels.get("component")
        or labels.get("sentinel_component")
        or spec.app
    )


def _owner_component(inv: Inventory, spec: SignalSpec, entity: str) -> str:
    if spec.entity_kind in ("url", "avi_vs", "db", "component") and "/" in entity:
        return entity
    app = inv.apps.get(spec.app)
    if app is not None and spec.entity_kind == "host":
        for comp in app.components:
            if entity in comp.hosts:
                return f"{spec.app}/{comp.id}"
    return spec.app


def _upsert_anomaly(
    session: Session,
    spec: SignalSpec,
    entity: str,
    finding: Finding,
    confidence: str,
    now: datetime,
) -> AnomalyRow:
    row = session.scalars(
        select(AnomalyRow).where(
            AnomalyRow.app == spec.app,
            AnomalyRow.signal == spec.id,
            AnomalyRow.entity == entity,
            AnomalyRow.detector == finding.detector,
            AnomalyRow.ended.is_(None),
        )
    ).first()
    if row is None:
        row = AnomalyRow(
            id=anomaly_id(spec.app, spec.id, entity, finding.at),
            app=spec.app,
            signal=spec.id,
            family=spec.family,
            entity_kind=spec.entity_kind,
            entity=entity,
            detector=finding.detector,
            started=finding.at,
            last_seen=now,
            ended=None,
            peak_score=finding.score,
            confidence=confidence,
            message=finding.message,
        )
        session.add(row)
    else:
        row.last_seen = now
        row.peak_score = max(row.peak_score, finding.score)
        if _CONF_RANK.get(confidence, 0) > _CONF_RANK.get(row.confidence, 0):
            row.confidence = confidence
        row.message = finding.message
    return row


def _close_stale(
    session: Session,
    active_keys: set[tuple[str, str, str, str]],
    detectors: tuple[str, ...],
    now: datetime,
) -> None:
    cutoff = now - timedelta(minutes=15)
    open_rows = session.scalars(
        select(AnomalyRow).where(AnomalyRow.ended.is_(None), AnomalyRow.detector.in_(detectors),
                                 ~AnomalyRow.id.like("demo-%"))  # stg_demo sample rows stay as seeded
    ).all()
    for row in open_rows:
        if (row.app, row.signal, row.entity, row.detector) not in active_keys and row.last_seen <= cutoff:
            row.ended = now


def _sync_anomaly_alerts(ctx: JobContext, session: Session, inv: Inventory, cfg: AnomalyConfig) -> None:
    engine = getattr(ctx, "alert_engine", None) or ctx.state.get("alert_engine")
    if engine is None:
        return
    min_rank = _CONF_RANK.get(cfg.alert_min_confidence, 2)
    # stg_demo sample rows (demo-*) never become alerts.
    open_rows = session.scalars(
        select(AnomalyRow).where(AnomalyRow.ended.is_(None), ~AnomalyRow.id.like("demo-%"))
    ).all()
    spec_by_key = {(s.app, s.id): s for s in catalogue(inv, cfg, _ctx_switches(ctx))}
    items: list[DetectedItem] = []
    for row in open_rows:
        if _CONF_RANK.get(row.confidence, 1) < min_rank:
            continue
        spec = spec_by_key.get((row.app, row.signal))
        comp_id = _owner_component(inv, spec, row.entity) if spec else row.app
        sev = "critical" if (row.confidence == "high" and row.family in ("slowness", "errors")) else "warning"
        items.append(
            DetectedItem(
                rule_id=f"anomaly/{row.family}/{row.signal}",
                component_id=comp_id,
                severity=sev,  # type: ignore[arg-type]
                value=row.peak_score,
                message=row.message,
            )
        )
    engine.sync_detected("anomaly", items, ctx.now)


def _pred_signals(ctx: JobContext):
    """Yield (app_id, sig_name, expr) for catalogue signals with a MetricsQL expression."""
    inv = ctx.inventory_store.current
    cfg = getattr(inv, "anomaly", None) or AnomalyConfig()
    for spec in catalogue(inv, cfg, _ctx_switches(ctx)):
        if spec.expr:
            yield spec.app, spec.id, spec.expr


def _baselines(ctx: JobContext) -> None:
    """Fit a 14-day hour-of-week baseline per catalogue signal and entity."""
    if ctx.metrics is None or ctx.engine is None:
        _mark_not_configured(ctx, "baselines")
        return
    inv = ctx.inventory_store.current
    cfg = getattr(inv, "anomaly", None) or AnomalyConfig()
    specs = [s for s in catalogue(inv, cfg, _ctx_switches(ctx)) if s.expr]

    with Session(ctx.engine) as s:
        for spec in specs:
            try:
                series_list = ctx.metrics.range(spec.expr or "", ctx.now - timedelta(days=14), ctx.now, 300)
            except StoreUnavailable:
                continue
            for ser in series_list:
                if not ser.points:
                    continue
                try:
                    bl = fit_baseline(ser.points)
                except NotEnoughHistory:
                    continue
                entity = _entity_name(spec, ser.labels)
                bid = baseline_id(spec.app, spec.id, entity)
                row = s.get(BaselineRow, bid)
                median = {str(k): v for k, v in bl.median.items()}
                mad = {str(k): v for k, v in bl.mad.items()}
                if row is None:
                    s.add(
                        BaselineRow(
                            id=bid,
                            app=spec.app,
                            signal=spec.id,
                            entity=entity,
                            median=median,
                            mad=mad,
                            updated_at=ctx.now,
                        )
                    )
                else:
                    row.median, row.mad, row.updated_at = median, mad, ctx.now
        s.commit()


def _anomalies(ctx: JobContext) -> None:
    """Detect spikes and cold-start anomalies across the catalogue."""
    if ctx.metrics is None or ctx.engine is None:
        _mark_not_configured(ctx, "anomalies")
        return
    inv = ctx.inventory_store.current
    cfg = getattr(inv, "anomaly", None) or AnomalyConfig()
    specs = [s for s in catalogue(inv, cfg, _ctx_switches(ctx)) if s.expr]
    cold_cache: dict[tuple[str, str, str], tuple[datetime, list[tuple[datetime, float]]]] = ctx.state.setdefault(
        "cold_start_24h", {}
    )

    with Session(ctx.engine) as s:
        baselines = {
            (r.app, r.signal, r.entity): r.to_baseline()
            for r in s.scalars(select(BaselineRow)).all()
        }
        if not baselines:
            _mark_not_configured(ctx, "anomalies")
            return

        raw_hits: list[tuple[SignalSpec, str, Finding]] = []
        by_entity: dict[str, list[tuple[str, Finding]]] = defaultdict(list)

        for spec in specs:
            try:
                series_list = ctx.metrics.range(spec.expr or "", ctx.now - timedelta(minutes=15), ctx.now, 300)
            except StoreUnavailable:
                continue
            for ser in series_list:
                if not ser.points:
                    continue
                entity = _entity_name(spec, ser.labels)
                bl = baselines.get((spec.app, spec.id, entity)) or baselines.get((spec.app, spec.id, ""))
                finding: Finding | None = None
                if bl is not None:
                    z_thr = cfg.z_for(spec.app, spec.id, cfg.spike.z)
                    finding = spike(bl, ser.points, z=z_thr, windows=cfg.spike.windows, bad=spec.bad)
                else:
                    ckey = (spec.app, spec.id, entity)
                    cached = cold_cache.get(ckey)
                    if cached is None or (ctx.now - cached[0]).total_seconds() >= 3600:
                        try:
                            hist_series = ctx.metrics.range(
                                spec.expr or "",
                                ctx.now - timedelta(hours=cfg.cold_start.hours),
                                ctx.now,
                                300,
                            )
                        except StoreUnavailable:
                            hist_series = []
                        hist_pts: list[tuple[datetime, float]] = []
                        for hs in hist_series:
                            if _entity_name(spec, hs.labels) == entity:
                                hist_pts = hs.points
                                break
                        cold_cache[ckey] = (ctx.now, hist_pts)
                    else:
                        hist_pts = cached[1]
                    z_thr = cfg.z_for(spec.app, spec.id, cfg.cold_start.z)
                    finding = cold_start(hist_pts, ser.points, z=z_thr, windows=cfg.cold_start.windows, bad=spec.bad)

                if finding is not None:
                    raw_hits.append((spec, entity, finding))
                    by_entity[entity].append((spec.id, finding))

        agreed = agreement(by_entity, minutes=cfg.agreement.minutes, min_signals=cfg.agreement.min_signals)
        active_keys: set[tuple[str, str, str, str]] = set()
        samples: list[Sample] = []

        for spec, entity, finding in raw_hits:
            ag_count = agreed.get(entity, 1)
            if ag_count >= 3 or finding.score >= 8.0:
                conf = "high"
            elif ag_count >= 2:
                conf = "medium"
            else:
                conf = "low"
            _upsert_anomaly(s, spec, entity, finding, conf, ctx.now)
            active_keys.add((spec.app, spec.id, entity, finding.detector))
            samples.append(
                Sample(
                    labels={
                        "sentinel_app": spec.app,
                        "signal": spec.id,
                        "entity": entity,
                        "family": spec.family,
                    },
                    value=finding.score,
                    at=ctx.now,
                    name="sentinel_anomaly_score",
                    reason=finding.message,
                )
            )
            samples.append(
                Sample(
                    labels={
                        "sentinel_app": spec.app,
                        "signal": spec.id,
                        "entity": entity,
                        "family": spec.family,
                    },
                    value=1.0,
                    at=ctx.now,
                    name="sentinel_anomaly",
                    reason=finding.message,
                )
            )

        _close_stale(s, active_keys, ("spike", "cold_start"), ctx.now)
        _sync_anomaly_alerts(ctx, s, inv, cfg)
        s.commit()

    if samples:
        ctx.writer.write(samples)


def _anomaly_creep(ctx: JobContext) -> None:
    """Detect 28-day slow resource creep (every 3600 s)."""
    if ctx.metrics is None or ctx.engine is None:
        _mark_not_configured(ctx, "anomaly_creep")
        return
    inv = ctx.inventory_store.current
    cfg = getattr(inv, "anomaly", None) or AnomalyConfig()
    specs = [s for s in catalogue(inv, cfg, _ctx_switches(ctx)) if s.expr and s.creep]

    with Session(ctx.engine) as s:
        active_keys: set[tuple[str, str, str, str]] = set()
        for spec in specs:
            try:
                series_list = ctx.metrics.range(spec.expr or "", ctx.now - timedelta(days=28), ctx.now, 3600)
            except StoreUnavailable:
                continue
            for ser in series_list:
                if not ser.points:
                    continue
                entity = _entity_name(spec, ser.labels)
                finding = creep(
                    ser.points,
                    pct_per_day=cfg.creep.pct_per_day,
                    min_days=cfg.creep.min_days,
                    bad=spec.bad,
                )
                if finding is not None:
                    _upsert_anomaly(s, spec, entity, finding, "low", ctx.now)
                    active_keys.add((spec.app, spec.id, entity, finding.detector))
        _close_stale(s, active_keys, ("creep",), ctx.now)
        s.commit()


def _change_points(ctx: JobContext) -> None:
    """Detect step shifts over the last day and record them as anomalies + metric points."""
    if ctx.metrics is None:
        _mark_not_configured(ctx, "change_points")
        return
    inv = ctx.inventory_store.current
    cfg = getattr(inv, "anomaly", None) or AnomalyConfig()
    specs = [s for s in catalogue(inv, cfg, _ctx_switches(ctx)) if s.expr]
    samples: list[Sample] = []

    if ctx.engine is not None:
        with Session(ctx.engine) as s:
            active_keys: set[tuple[str, str, str, str]] = set()
            for spec in specs:
                try:
                    series_list = ctx.metrics.range(spec.expr or "", ctx.now - timedelta(days=1), ctx.now, 300)
                except StoreUnavailable:
                    continue
                for ser in series_list:
                    if not ser.points:
                        continue
                    entity = _entity_name(spec, ser.labels)
                    finding = shift(ser.points, bad=spec.bad)
                    if finding is not None:
                        _upsert_anomaly(s, spec, entity, finding, "low", ctx.now)
                        active_keys.add((spec.app, spec.id, entity, finding.detector))
                        samples.append(
                            Sample(
                                labels={"sentinel_app": spec.app, "signal": spec.id, "entity": entity},
                                value=1.0,
                                at=finding.at,
                                name="sentinel_change_point",
                            )
                        )
            _close_stale(s, active_keys, ("shift",), ctx.now)
            s.commit()

    if samples:
        ctx.writer.write(samples)


def _log_patterns(ctx: JobContext) -> None:
    """Mine log templates per app/component, keeping miner state between runs, and save findings."""
    if ctx.log_store is None or ctx.engine is None:
        _mark_not_configured(ctx, "log_patterns")
        return

    miner: PatternMiner = ctx.state.setdefault("pattern_miner", PatternMiner())
    sw = _ctx_switches(ctx)
    exc_rx = re.compile(r"(?i)(exception|error:|caused by|traceback)")
    inv = ctx.inventory_store.current
    cfg = getattr(inv, "anomaly", None) or AnomalyConfig()

    from sqlalchemy import inspect as sa_inspect
    from sentinel.predict.model_state import LogTemplateStateRow

    with Session(ctx.engine) as s:
        has_state_table = sa_inspect(s.get_bind()).has_table("log_template_state")
        if has_state_table and not ctx.state.get("pattern_miner_loaded"):
            saved = s.get(LogTemplateStateRow, "__all__")
            if saved is not None and saved.state:
                miner.load_state(saved.state)
            ctx.state["pattern_miner_loaded"] = True
        for app_id, app in inv.apps.items():
            if not app.enabled or not sw.is_on("app", app_id):
                continue
            try:
                lines = ctx.log_store.search(
                    LogQuery(start=ctx.now - timedelta(minutes=10), end=ctx.now, app=app_id, limit=5000)
                )
            except StoreUnavailable:
                continue

            by_comp: dict[str, list] = defaultdict(list)
            for ln in lines:
                by_comp[ln.component or app_id].append(ln)

            for comp_id, comp_lines in by_comp.items():
                miner_key = f"{app_id}/{comp_id}"
                existing = {
                    r.template: r
                    for r in s.scalars(
                        select(LogPatternRow).where(
                            LogPatternRow.app == app_id, LogPatternRow.component == comp_id
                        )
                    )
                }
                baselines = {t: r.baseline_10m for t, r in existing.items()}
                for f in miner.mine(miner_key, [ln.message for ln in comp_lines], ctx.now, baselines=baselines):
                    flag = f.flag
                    if flag == "new" and exc_rx.search(f.template):
                        flag = "new_exception"
                    row = existing.get(f.template)
                    if row is None:
                        s.add(
                            LogPatternRow(
                                id=pattern_id(app_id, f.template, comp_id),
                                app=app_id,
                                component=comp_id,
                                template=f.template,
                                first_seen=f.first_seen,
                                last_seen=ctx.now,
                                count_10m=f.count_10m,
                                baseline_10m=float(f.count_10m),
                                flag=flag,
                            )
                        )
                    else:
                        row.baseline_10m = round(0.9 * row.baseline_10m + 0.1 * f.count_10m, 3)
                        row.count_10m = f.count_10m
                        row.last_seen = ctx.now
                        row.flag = flag

                    if flag in ("new", "new_exception", "surging"):
                        spec = SignalSpec(
                            id="logs.pattern",
                            family="logs",
                            entity_kind="component",
                            expr=None,
                            entity_label="sentinel_component",
                            app=app_id,
                            unit="lines",
                            bad="up",
                        )
                        conf = "medium" if flag == "new_exception" else "low"
                        score_v = float(f.count_10m) / max(1.0, f.baseline_10m) if f.baseline_10m else float(f.count_10m)
                        finding = Finding(
                            detector="spike" if flag == "surging" else "cold_start",
                            score=round(score_v, 2),
                            at=ctx.now,
                            message=f"{flag}: {f.template[:80]} ({f.count_10m} vs {f.baseline_10m:.1f})",
                        )
                        arow = _upsert_anomaly(s, spec, comp_id, finding, conf, ctx.now)
                        samples = [ln.message[:200] for ln in comp_lines[:3]]
                        arow.explain = {**(arow.explain or {}), "samples": samples, "flag": flag}
        if has_state_table:
            saved_row = s.get(LogTemplateStateRow, "__all__")
            blob = miner.dump_state()
            if saved_row is None:
                s.add(LogTemplateStateRow(app="__all__", state=blob, saved_at=ctx.now))
            else:
                saved_row.state = blob
                saved_row.saved_at = ctx.now
        _sync_anomaly_alerts(ctx, s, inv, cfg)
        s.commit()


def _log_anomalies(ctx: JobContext) -> None:
    """Detect log error spikes, error-ratio spikes, and log silence via ClickHouse counts()."""
    if ctx.log_store is None or ctx.engine is None:
        _mark_not_configured(ctx, "log_anomalies")
        return
    from sentinel.fleet import AgentRow

    inv = ctx.inventory_store.current
    cfg = getattr(inv, "anomaly", None) or AnomalyConfig()
    sw = _ctx_switches(ctx)
    if not cfg.families.logs or not sw.is_on("collector", "anomaly_logs"):
        return

    with Session(ctx.engine) as s:
        down_hosts = {
            r.host
            for r in s.scalars(select(AgentRow).where(AgentRow.state == "silent")).all()
        }
        active_keys: set[tuple[str, str, str, str]] = set()
        recent_cutoff = ctx.now - timedelta(minutes=15)

        for app_id, app in inv.apps.items():
            if not app.enabled or not sw.is_on("app", app_id):
                continue
            try:
                rows = ctx.log_store.counts(
                    LogQuery(start=ctx.now - timedelta(days=7), end=ctx.now, app=app_id),
                    by=["component"],
                    step_seconds=300,
                )
            except StoreUnavailable:
                continue

            by_comp: dict[str, list[tuple[datetime, int, int]]] = defaultdict(list)
            for cr in rows:
                comp = cr.key[0] if cr.key else app_id
                bucket = cr.bucket if cr.bucket.tzinfo else cr.bucket.replace(tzinfo=timezone.utc)
                by_comp[comp].append((bucket, cr.total, cr.errors))

            for comp, pts in by_comp.items():
                hist_err = [(t, float(err)) for t, _tot, err in pts if t < recent_cutoff]
                rec_err = [(t, float(err)) for t, _tot, err in pts if t >= recent_cutoff]
                if len(rec_err) >= 2 and len(hist_err) >= 6:
                    hit = cold_start(hist_err, rec_err, z=cfg.cold_start.z, windows=min(2, len(rec_err)), bad="up")
                    if hit is not None:
                        spec = SignalSpec("logs.errors", "logs", "component", None, "sentinel_component", app_id, "lines", "up")
                        _upsert_anomaly(s, spec, comp, hit, "medium", ctx.now)
                        active_keys.add((app_id, "logs.errors", comp, hit.detector))

                rec_tot = sum(tot for t, tot, _err in pts if t >= recent_cutoff)
                if rec_tot >= 50:
                    hist_ratio = [(t, (err / tot) if tot else 0.0) for t, tot, err in pts if t < recent_cutoff and tot > 0]
                    rec_ratio = [(t, (err / tot) if tot else 0.0) for t, tot, err in pts if t >= recent_cutoff and tot > 0]
                    if len(rec_ratio) >= 2 and len(hist_ratio) >= 6:
                        hit = cold_start(hist_ratio, rec_ratio, z=cfg.cold_start.z, windows=min(2, len(rec_ratio)), bad="up")
                        if hit is not None:
                            spec = SignalSpec("logs.error_ratio", "logs", "component", None, "sentinel_component", app_id, "ratio", "up")
                            _upsert_anomaly(s, spec, comp, hit, "medium", ctx.now)
                            active_keys.add((app_id, "logs.error_ratio", comp, hit.detector))

                comp_hosts = []
                if "/" in comp:
                    cobj = inv.components.get(comp)
                    comp_hosts = cobj.hosts if cobj else []
                if not (comp_hosts and all(h in down_hosts for h in comp_hosts)):
                    hist_vol = [float(tot) for t, tot, _err in pts if t < recent_cutoff]
                    base_vol = (sum(hist_vol) / len(hist_vol)) if hist_vol else 0.0
                    rec_vol = [(t, float(tot)) for t, tot, _err in pts if t >= recent_cutoff]
                    hit_sil = silence(rec_vol, base_vol, pct=cfg.silence.pct_of_baseline, minutes=cfg.silence.minutes)
                    if hit_sil is not None:
                        spec = SignalSpec("logs.volume", "logs", "component", None, "sentinel_component", app_id, "lines", "down")
                        _upsert_anomaly(s, spec, comp, hit_sil, "low", ctx.now)
                        active_keys.add((app_id, "logs.volume", comp, hit_sil.detector))

        _close_stale(s, active_keys, ("silence",), ctx.now)
        _sync_anomaly_alerts(ctx, s, inv, cfg)
        s.commit()


def _slo_burn(ctx: JobContext) -> None:
    """Evaluate fast (1h) and slow (6h) SLO error-budget burn rates per app."""
    if ctx.metrics is None:
        _mark_not_configured(ctx, "slo_burn")
        return
    engine = getattr(ctx, "alert_engine", None) or ctx.state.get("alert_engine")
    if engine is None:
        return
    from sentinel.slo import SLO, burn

    sw = _ctx_switches(ctx)
    items: list[DetectedItem] = []
    for app_id, app in ctx.inventory_store.current.apps.items():
        if not app.enabled or not sw.is_on("app", app_id) or not getattr(app, "slo_objective", None):
            continue
        slo = SLO(app=app_id, objective=app.slo_objective, window_days=30)
        try:
            s1h = ctx.metrics.instant(f'avg_over_time((sentinel_app_status{{sentinel_app="{app_id}"}} >= bool 2)[1h:1m])')
            s6h = ctx.metrics.instant(f'avg_over_time((sentinel_app_status{{sentinel_app="{app_id}"}} >= bool 2)[6h:5m])')
        except StoreUnavailable:
            continue
        err_1h = float(s1h[0].value) if s1h else 0.0
        err_6h = float(s6h[0].value) if s6h else 0.0
        res = burn(slo, error_rate_1h=err_1h, error_rate_6h=err_6h)
        if res["fast_alert"] and res["slow_alert"]:
            items.append(
                DetectedItem(
                    rule_id=f"slo/{app_id}/burn",
                    component_id=app_id,
                    severity="critical",
                    value=res["burn_rate_1h"],
                    message=f"SLO fast burn {res['burn_rate_1h']}x (6h {res['burn_rate_6h']}x)",
                )
            )
        elif res["slow_alert"]:
            items.append(
                DetectedItem(
                    rule_id=f"slo/{app_id}/burn",
                    component_id=app_id,
                    severity="warning",
                    value=res["burn_rate_6h"],
                    message=f"SLO slow burn {res['burn_rate_6h']}x",
                )
            )
    engine.sync_detected("slo", items, ctx.now)
