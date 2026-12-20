"""The worker job list. Collection, health, alert and housekeeping jobs live here;
the other jobs are in predict_jobs, correlate_jobs and estate_jobs."""
from datetime import datetime, time as dt_time, timedelta
import logging
from pathlib import Path
import subprocess

from sentinel.alerts.engine import AlertEngine, AlertRow
from sentinel.alerts.rules import AlertRule, AlertRuleRow
from sentinel.collect.checks import run_check
from sentinel.collect.pollers.avi import AviController, poll_avi
from sentinel.collect.pollers.nas import RestNasClient, SnmpNasClient, poll_nas
from sentinel.collect.pollers.url import check_url
from sentinel.collect.writer import reason_class
from sentinel.health.evaluator import evaluate as evaluate_health
from sentinel.itsm.models import ChangeRow
from sentinel.jobs.archive_logs import archive_day
from sentinel.jobs.backup_status import check_backups
from sentinel.inventory.graph import DependencyGraph
from sentinel.maintenance import (
    CHANGE_ACTIVE_STATES,
    MaintenanceWindow,
    MaintenanceWindowRow,
    active_windows,
    is_in_maintenance,
)
from sentinel.packs.base import pack_for
from sentinel.reports.render import is_schedule_due, render_report
from sentinel.secrets import get_secret
from sentinel.stores.metrics import Sample
from sentinel.worker import Job, JobContext

from sentinel.jobs.common import _ctx_switches, _mark_not_configured, _tag_comp, bounded_map  # noqa: F401
from sentinel.jobs.issue_jobs import _sync_dynatrace, _sync_issues, _sync_rota
from sentinel.jobs.db_jobs import _run_db_queries  # noqa: F401
from sentinel.jobs.predict_jobs import (  # noqa: F401
    _pred_signals,
    _baselines,
    _anomalies,
    _anomaly_creep,
    _change_points,
    _log_patterns,
    _log_anomalies,
    _slo_burn,
)
from sentinel.jobs.correlate_jobs import (  # noqa: F401
    _get_snow,
    _problem_from_row,
    _correlate,
    _sync_changes,
    _missed_detections,
    _send_pending_incidents,
)
from sentinel.jobs.estate_jobs import (  # noqa: F401
    _groups,
    _fleet,
    _host_changes,
    _cve_scan,
    _shared_not_ready,
    _poll_directory,
    _gateway_config,
)

logger = logging.getLogger(__name__)


def _poll_avi(ctx: JobContext) -> None:
    if not ctx.settings.avi_url:
        return
    sw = _ctx_switches(ctx)
    if not sw.is_on("collector", "avi"):
        return
    avi_comps = [
        (cid, comp)
        for cid, comp in ctx.inventory_store.current.components.items()
        if comp.kind == "avi_vs" and comp.enabled and sw.is_on("component", cid)
    ]
    if not avi_comps:
        return
    user = get_secret(ctx.settings.avi_user_secret)
    pw = get_secret(ctx.settings.avi_password_secret)
    samples: list[Sample] = []
    with ctx.make_http() as http:
        ctrl = AviController(ctx.settings.avi_url, user, pw, http=http)
        for cid, comp in avi_comps:
            samples.extend(_tag_comp(poll_avi(comp, ctrl, now=ctx.now, breakers=ctx.breakers), cid))
        if ctx.engine is not None and sw.is_on("collector", "avi_members"):
            _discover_avi_members(ctx, ctrl, avi_comps)
    if samples:
        ctx.writer.write(samples)


def _discover_avi_members(ctx: JobContext, ctrl: AviController, avi_comps: list) -> None:
    """Record which servers sit behind each Avi virtual service (links for the estate map)."""
    from sqlalchemy.orm import Session

    from sentinel.collect.pollers.avi import discover_pool_members, vs_addresses, vs_name
    from sentinel.inventory.depmap import Link, avi_node, host_node
    from sentinel.inventory.links import record_links

    links: list[Link] = []
    try:
        vs_list = ctrl.list_virtual_services()
    except Exception as exc:
        logger.warning("Avi pool member discovery: cannot list virtual services: %s", exc)
        return
    for cid, comp in avi_comps:
        try:
            found = discover_pool_members(comp, ctrl, vs_list)
        except Exception as exc:  # one bad virtual service must not stop the others
            logger.warning("Avi pool member discovery failed for %s: %s", cid, exc)
            continue
        for vs, members in found.items():
            links.extend(Link(avi_node(vs), host_node(m), "routes_to", "avi", 1.0, ctx.now) for m in members)
        # VIP addresses, so probe connections to a VIP map to the virtual service.
        targets = set(comp.hosts) if comp.hosts else {comp.name}
        for vs_obj in vs_list:
            name = vs_name(vs_obj)
            if name in targets:
                links.extend(Link(avi_node(name), f"ip:{a}", "has_address", "avi", 1.0, ctx.now) for a in vs_addresses(vs_obj))
    if links:
        with Session(ctx.engine) as s:
            record_links(s, links, ctx.now)
            s.commit()

def _discover_k8s_volumes(ctx: JobContext) -> None:
    """Which NAS exports each Kubernetes namespace mounts (links for the dependency map)."""
    if ctx.engine is None:
        return
    from sqlalchemy.orm import Session

    from sentinel.collect.pollers.k8s_volumes import list_persistent_volumes, nfs_volumes, volume_links
    from sentinel.inventory.links import record_links


    sw = _ctx_switches(ctx)
    if not sw.is_on("collector", "k8s_volumes"):
        return
    inv = ctx.inventory_store.current
    clusters = [
        (cid, c) for cid, c in inv.components.items()
        if c.kind == "k8s_cluster" and c.enabled and c.api_url and c.secret and sw.is_on("component", cid)
    ]
    if not clusters:
        _mark_not_configured(ctx, "discover_k8s_volumes")
        return
    exports = [h for c in inv.components.values() if c.kind == "nas_share" for h in c.hosts]
    links = []
    with ctx.make_http() as http:
        for cid, comp in clusters:
            try:
                pvs = list_persistent_volumes(comp.api_url, get_secret(comp.secret), http)
            except Exception as exc:  # one cluster down must not stop the others
                logger.warning("K8s volume discovery failed for %s: %s", cid, exc)
                continue
            links += volume_links(comp.cluster_name or cid, nfs_volumes(pvs), exports, ctx.now)
    if links:
        with Session(ctx.engine) as s:
            record_links(s, links, ctx.now)
            s.commit()


def _discover_service_map(ctx: JobContext) -> None:
    """App-to-app "calls" links from the traces service graph (phase 2 tracing)."""
    if ctx.engine is None or ctx.metrics is None:
        return
    from sqlalchemy.orm import Session

    from sentinel.inventory.links import record_links
    from sentinel.stores.traces import service_graph_links

    sw = _ctx_switches(ctx)
    inv = ctx.inventory_store.current
    if not sw.is_on("collector", "traces") or not any(a.tracing.enabled for a in inv.apps.values()):
        _mark_not_configured(ctx, "discover_service_map")
        return
    links = service_graph_links(ctx.metrics, inv, ctx.now)
    if links:
        with Session(ctx.engine) as s:
            record_links(s, links, ctx.now)
            s.commit()


def _placeholder_urls(hosts: list[str] | None) -> bool:
    from sentinel.setup_check import all_placeholders

    return all_placeholders(hosts)


def _app_not_set_up(app, settings=None) -> bool:
    from sentinel.setup_check import app_not_set_up

    return app_not_set_up(app, settings)


def _check_urls(ctx: JobContext) -> None:
    sw = _ctx_switches(ctx)
    url_comps = [
        (cid, comp)
        for cid, comp in ctx.inventory_store.current.components.items()
        if comp.kind == "url" and comp.enabled and sw.is_on("component", cid)
    ]
    if not url_comps:
        return
    samples: list[Sample] = []
    ready = []
    for cid, comp in url_comps:
        from sentinel.setup_check import is_unfilled

        if (not ctx.settings.alert_on_placeholder_endpoints and _placeholder_urls(comp.hosts)) or (
            comp.hosts and all(is_unfilled(h) for h in comp.hosts)
        ):
            # Not filled in yet: say why (Data readiness) instead of a failed check and a page.
            app_id = cid.split("/", 1)[0]
            samples.append(Sample({"sentinel_app": app_id, "sentinel_component": cid, "reason": "not_configured"},
                                  1.0, ctx.now, "url_up_reason"))
        else:
            ready.append((cid, comp))
    url_comps = ready
    def one_url(item: tuple) -> list[Sample]:
        cid, comp = item
        try:
            return _tag_comp(
                check_url(comp, http, ctx.now, breakers=ctx.breakers, transport_probe=ctx.transport_probe),
                cid,
            )
        except Exception as exc:  # noqa: BLE001 - one bad URL must not stop the others
            logger.warning("URL check %s failed: %s", cid, exc)
            return []

    # Final plan C3: at most budget_url checks run at the same time.
    with ctx.make_http() as http:
        for got in bounded_map(url_comps, one_url, int(getattr(ctx.settings, "budget_url", 20)), "url-check"):
            samples.extend(got)
    if samples:
        ctx.writer.write(samples)

def _poll_nas(ctx: JobContext) -> None:
    """NAS capacity: over SNMP for shares with protocol: snmp, else from SENTINEL_NAS_REST_URL."""
    sw = _ctx_switches(ctx)
    if not sw.is_on("collector", "nas"):
        return
    nas_comps = [
        (cid, comp)
        for cid, comp in ctx.inventory_store.current.components.items()
        if comp.kind == "nas_share" and comp.enabled and sw.is_on("component", cid)
        and (comp.protocol == "snmp" or ctx.settings.nas_rest_url)
    ]
    if not nas_comps:
        return
    samples: list[Sample] = []
    with ctx.make_http() as http:
        rest = RestNasClient(ctx.settings.nas_rest_url, http=http) if ctx.settings.nas_rest_url else None
        for cid, comp in nas_comps:
            client = rest
            if comp.protocol == "snmp":
                try:
                    community = get_secret(comp.secret) if comp.secret else ""
                except Exception as exc:  # noqa: BLE001 - one missing secret must not stop the others
                    logger.warning("NAS %s: SNMP community secret %s not read: %s", cid, comp.secret, exc)
                    continue
                client = SnmpNasClient(community=community, host=comp.filer_host, port=comp.port or 161, volumes=comp.volumes)
            samples.extend(_tag_comp(poll_nas(comp, client, now=ctx.now, breakers=ctx.breakers), cid))
    if samples:
        ctx.writer.write(samples)

def _run_checks(ctx: JobContext) -> None:
    checks_dir = ctx.settings.inventory_dir / "checks"
    if not checks_dir.exists():
        return
    sw = _ctx_switches(ctx)
    samples: list[Sample] = []
    for cid, comp in ctx.inventory_store.current.components.items():
        if comp.kind == "custom_check":
            if not comp.enabled or not sw.is_on("component", cid) or not sw.is_on("check", cid):
                continue
            script = checks_dir / f"{comp.id}.py"
            if script.exists():
                res = run_check(comp, script)
                status_val = {"ok": 1.0, "warning": 0.5, "critical": 0.0}.get(res.status, 0.0)
                labels = {"sentinel_component": comp.id}
                samples.append(
                    Sample(
                        labels=dict(labels),
                        value=status_val,
                        at=ctx.now,
                        name="custom_check_status",
                        reason=res.message,
                    )
                )
                samples.append(
                    Sample(
                        labels=dict(labels),
                        value=res.duration_ms,
                        at=ctx.now,
                        name="custom_check_duration_ms",
                    )
                )
                for mname, mval in res.metrics.items():
                    samples.append(
                        Sample(labels=dict(labels), value=float(mval), at=ctx.now, name=mname)
                    )
    if samples:
        ctx.writer.write(samples)

def _run_journeys(ctx: JobContext) -> None:
    """Golden journeys from the app YAML files, each on its own interval (every_s)."""
    from sqlalchemy.orm import Session

    from sentinel.journeys.schedule import run_due

    inv = ctx.inventory_store.current
    if ctx.engine is None or not any(app.journeys for app in inv.apps.values()):
        return
    sw = _ctx_switches(ctx)
    if not sw.is_on("collector", "journeys"):
        return
    with Session(ctx.engine) as s, ctx.make_http() as http:
        samples = run_due(s, inv, ctx.now, sw.is_on, http, get_secret=get_secret)
    if samples:
        ctx.writer.write(samples)

def _active_windows(ctx: JobContext) -> tuple[list[MaintenanceWindow], set[str]]:
    windows: list[MaintenanceWindow] = []
    maint_comps: set[str] = set()
    if ctx.engine is None:
        return windows, maint_comps

    from sqlalchemy import or_, select
    from sqlalchemy.orm import Session

    with Session(ctx.engine) as s:
        active_mw = select(MaintenanceWindowRow).where(
            MaintenanceWindowRow.start <= ctx.now,
            or_(MaintenanceWindowRow.end.is_(None), MaintenanceWindowRow.end >= ctx.now),
        )
        for row in s.scalars(active_mw).all():
            windows.append(
                MaintenanceWindow(
                    id=row.id,
                    scope=row.scope or {},
                    start=row.start,
                    end=row.end,
                    reason=row.reason,
                    created_by=row.created_by,
                )
            )
        # Changes being worked on, or closed within the last 30 minutes. A change
        # that overruns its planned end keeps holding until it is closed.
        recent_changes = s.scalars(
            select(ChangeRow).where(
                ChangeRow.state.in_(CHANGE_ACTIVE_STATES),
                or_(ChangeRow.actual_start <= ctx.now, ChangeRow.planned_start <= ctx.now),
                or_(ChangeRow.closed_at.is_(None), ChangeRow.closed_at >= ctx.now - timedelta(minutes=30)),
            )
        ).all()
        inventory = ctx.inventory_store.current
        windows = active_windows(
            ctx.now,
            inventory=inventory,
            graph=DependencyGraph(inventory),
            manual=windows,
            changes=list(recent_changes),
        )
    for cid in ctx.inventory_store.current.components:
        if is_in_maintenance(cid, windows):
            maint_comps.add(cid)
    return windows, maint_comps

def _evaluate_status(ctx: JobContext) -> None:
    if ctx.metrics is None:
        return
    from sentinel.health.host_pct import derive_host_pct

    try:
        # cpu/mem/disk_used_pct for health rules, Capacity and app pages (from host metrics).
        derive_host_pct(ctx.metrics, ctx.writer, ctx.now)
    except Exception as exc:  # never block the status evaluation
        logger.warning("derive_host_pct failed: %s", exc)
    _, maint_comps = _active_windows(ctx)
    evaluate_health(
        ctx.inventory_store.current,
        ctx.metrics,
        ctx.now,
        maintenance_components=maint_comps,
        writer=ctx.writer,
        switches=_ctx_switches(ctx),
        freshness_s=60.0 * max(1, int(getattr(ctx.settings, "freshness_multiplier", 3) or 3)),
    )

def builtin_alert_rules(inventory, sw, settings=None) -> dict[str, AlertRule]:
    """Rules that come from packs, key signals, the built-in "app down" checks and shared LDAP/SSO."""
    from sentinel.collect.pollers.directory import directory_alert_rules
    from sentinel.packs.base import app_down_rules, signal_alert_rules

    rules_by_id: dict[str, AlertRule] = {}
    for app_id, app_obj in inventory.apps.items():
        if not app_obj.enabled or not sw.is_on("app", app_id):
            continue
        pack = pack_for(app_obj.pack or app_id)
        for r in pack.default_rules():
            rules_by_id[r.id] = r
        signals = pack.key_signals(app_obj)
        for r in signal_alert_rules(signals, app_obj):
            rules_by_id[r.id] = r
        if _app_not_set_up(app_obj, settings):
            continue  # example URLs: no "down" pages until the real endpoint is filled in
        for r in app_down_rules(app_obj, signals):
            rules_by_id[r.id] = r

    shared_on = {sid: item for sid, item in inventory.shared.items() if item.enabled and sw.is_on("shared", sid)}
    for r in directory_alert_rules(shared_on):
        rules_by_id[r.id] = r
    for r in probe_alert_rules():
        rules_by_id[r.id] = r
    for r in expiry_alert_rules(settings):
        rules_by_id[r.id] = r
    return rules_by_id


def expiry_alert_rules(settings=None) -> list[AlertRule]:
    """Final plan E3: one rule per expiry-ladder step for credentials and certificates from
    the credentials: blocks (sentinel_credential_days_left, written daily by credential_expiry).

    Each step is its own rule, so crossing a step notifies once and the alert stays open until
    the item is renewed. Steps of 30 days or less alert (30 warning, 15/7/1 critical); the 90
    and 60 day steps are left to the Licences page and At risk list. The job runs once a day,
    so the query looks back 26 h instead of the default 5 minutes."""
    from sentinel.alerts.expiry_ladder import DEFAULT_EXPIRY_LADDER, expiry_step_and_severity

    ladder = list(getattr(settings, "expiry_ladder_days", None) or DEFAULT_EXPIRY_LADDER)
    rules = []
    for step in sorted({int(d) for d in ladder if 0 < int(d) <= 30}, reverse=True):
        _, sev, _page = expiry_step_and_severity(step, ladder)
        rules.append(AlertRule(
            id=f"credential-expiry-{step}d",
            name=f"Certificate or credential expires within {step} day{'s' if step != 1 else ''}",
            kind="threshold",
            query="min by (sentinel_app, credential) (last_over_time(sentinel_credential_days_left[26h]))",
            op="<=", threshold=float(step), for_s=0,
            severity="critical" if sev == "critical" else "warning",
        ))
    return rules


def probe_alert_rules() -> list[AlertRule]:
    """Rules on what the host probe reports (final plan D1/D3). No series, no alert: a path
    is only checked once its target is a real address, a service once it is listed."""
    return [
        AlertRule(
            id="probe-path-down", name="Network path down (3 checks)", kind="threshold",
            query='probe_path_up{expect!="blocked"}', op="<", threshold=1.0, for_s=180, severity="critical",
        ),
        AlertRule(
            id="probe-path-should-be-blocked", name="Firewall rule open: path should be blocked", kind="threshold",
            query='probe_path_up{expect="blocked"}', op="<", threshold=1.0, for_s=120, severity="critical",
        ),
        AlertRule(
            id="probe-service-down", name="Required service not running", kind="threshold",
            query="probe_service_up", op="<", threshold=1.0, for_s=180, severity="warning",
        ),
    ]

def _alerts(ctx: JobContext) -> None:
    if ctx.metrics is None:
        return
    sw = _ctx_switches(ctx)
    rules_by_id = builtin_alert_rules(ctx.inventory_store.current, sw, ctx.settings)

    if ctx.engine is not None:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        with Session(ctx.engine) as s:
            for row in s.scalars(select(AlertRuleRow)).all():
                rules_by_id[row.id] = AlertRule(
                    id=row.id,
                    name=row.name,
                    kind=row.kind,  # type: ignore[arg-type]
                    query=row.query,
                    op=row.op,  # type: ignore[arg-type]
                    threshold=row.threshold,
                    for_s=row.for_s,
                    severity=row.severity,  # type: ignore[arg-type]
                    scope=row.scope or {},
                    notify=row.notify or [],
                    all_of=row.all_of or [],
                )

    windows, _ = _active_windows(ctx)
    engine = ctx.alert_engine
    if engine is None:
        engine = AlertEngine(list(rules_by_id.values()), ctx.metrics, switches=sw)
        ctx.alert_engine = engine
    else:
        engine.rules = list(rules_by_id.values())
        engine.switches = sw
    engine.settings = ctx.settings
    engine.log_store = ctx.log_store
    # Owner team e-mails (teams.yaml) and the staging/prod split need the inventory.
    engine.inventory = ctx.inventory_store.current
    engine.set_windows(lambda _now: windows)
    engine.tick(ctx.now)

    held_samples = [Sample(labels={}, value=float(engine.last_unknown_count), at=ctx.now, name="sentinel_alert_rules_unknown")]
    if engine.last_all_held:
        held_samples.append(Sample(labels={"reason": "store_unavailable"}, value=1.0, at=ctx.now, name="sentinel_alerts_held"))
    if ctx.writer is not None:
        ctx.writer.write(held_samples)

    if ctx.engine is not None:
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        firing = {a.id: a for a in engine.firing_alerts()}
        with Session(ctx.engine) as s:
            for aid, alert in firing.items():
                existing = s.get(AlertRow, aid)
                if existing is None:
                    s.add(
                        AlertRow(
                            id=alert.id,
                            rule_id=alert.rule_id,
                            component_id=alert.component_id,
                            started_at=alert.started_at,
                            ended_at=None,
                            severity=alert.severity,
                            last_value=alert.last_value,
                        )
                    )
                else:
                    existing.last_value = alert.last_value
            # stg_demo alerts (demo-*) are sample data: the evaluator never closes them.
            open_rows = s.scalars(
                select(AlertRow).where(AlertRow.ended_at.is_(None), ~AlertRow.id.like("demo-%"))
            ).all()
            for row in open_rows:
                if row.id not in firing:
                    row.ended_at = ctx.now
            s.commit()

def _archive_logs(ctx: JobContext) -> None:
    if ctx.log_store is None or ctx.settings.archive_dir is None:
        return
    day = (ctx.now - timedelta(days=1)).date()
    archive_day(ctx.log_store, day, Path(ctx.settings.archive_dir))

def _purge_history(ctx: JobContext) -> None:
    if ctx.engine is None:
        return
    from sqlalchemy.orm import Session

    from sentinel.retention import purge_old_history

    with Session(ctx.engine) as s:
        deleted = purge_old_history(
            s,
            ctx.now,
            ctx.settings.retention_days,
            ctx.settings.audit_retention_days,
            ctx.settings.archive_dir,
        )
    logger.info("Retention purge: %s", deleted)
    ctx.writer.write([
        Sample(labels={"table": table}, value=float(n), at=ctx.now, name="sentinel_retention_deleted_rows")
        for table, n in deleted.items()
    ])

def _stuck_runs(ctx: JobContext) -> None:
    if ctx.engine is None:
        return
    from sqlalchemy.orm import Session

    from sentinel.retention import close_stuck_runs

    with Session(ctx.engine) as s:
        close_stuck_runs(s, ctx.now)


def _escalate_alerts(ctx: JobContext) -> None:
    """Email the secondary on-call person about critical alerts nobody acknowledged in time."""
    if ctx.engine is None:
        return
    from datetime import timedelta as _td

    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from sentinel.alerts.notify import send_email
    from sentinel.api.inbox import InboxItem, check_escalations
    from sentinel.oncall.rota import current_shift

    settings = ctx.settings
    _, maint_comps = _active_windows(ctx)
    with Session(ctx.engine) as s:
        rows = s.scalars(
            select(AlertRow).where(
                AlertRow.ended_at.is_(None),
                AlertRow.severity == "critical",
                AlertRow.acknowledged_by.is_(None),
                AlertRow.escalated_at.is_(None),
                ~AlertRow.id.like("demo-%"),  # never page anyone about stg_demo sample alerts
            )
        ).all()
        rows = [r for r in rows if r.component_id not in maint_comps]
        if not rows:
            return
        shift = current_shift(s, ctx.now, settings.oncall_region)
        to = shift.secondary if shift and shift.secondary else settings.escalation_email
        if not to:
            logger.warning("%d critical alerts need escalation but there is no on-call rota or escalation e-mail", len(rows))
            return
        by_id = {r.id: r for r in rows}
        items = [InboxItem(id=r.id, severity=r.severity, component_id=r.component_id, started_at=r.started_at) for r in rows]

        def _send(item: InboxItem, recipient: str) -> None:
            row = by_id[item.id]
            minutes = int((ctx.now - row.started_at).total_seconds() // 60)
            sent = send_email(
                settings,
                f"[SENTINEL] Escalated: critical alert on {row.component_id} not acknowledged",
                f"Alert {row.rule_id} on {row.component_id} has been critical for {minutes} minutes "
                f"and nobody has acknowledged it.\n\nAcknowledge it on the Alerts & On-Call page.",
                [recipient],
            )
            if sent:
                row.escalated_at = ctx.now

        check_escalations(items, ctx.now, to, _send, after=_td(minutes=settings.escalation_after_min))
        s.commit()


def _reload_inventory(ctx: JobContext) -> None:
    inv_dir = ctx.settings.inventory_dir
    if (inv_dir / ".git").exists():
        subprocess.run(["git", "-C", str(inv_dir), "pull", "--ff-only"], check=False, timeout=30)
    ctx.inventory_store.reload()

def _upsert_pack_fact(session, app_id: str, kind: str, key: str, value: str, detail: dict, now) -> None:
    import json
    from sqlalchemy import select
    from sentinel.packs.facts import PackFactRow

    row = session.scalars(
        select(PackFactRow).where(PackFactRow.app == app_id, PackFactRow.kind == kind, PackFactRow.key == key)
    ).first()
    if row is None:
        row = PackFactRow(app=app_id, kind=kind, key=key, value=value, detail_json=json.dumps(detail), updated_at=now)
        session.add(row)
    else:
        row.value = value
        row.detail_json = json.dumps(detail)
        row.updated_at = now

# When each app's size counts were last read. Counting can page through every repository,
# so it runs every app_counts_interval_s (15 minutes by default), not every minute.
_LAST_COUNTS: dict[str, datetime] = {}


def _poll_packs(ctx: JobContext) -> None:
    sw = _ctx_switches(ctx)
    active_apps = [
        (app_id, app)
        for app_id, app in ctx.inventory_store.current.apps.items()
        if app.enabled and sw.is_on("app", app_id)
    ]
    if not active_apps:
        return
    samples: list[Sample] = []
    facts: list[tuple[str, str, str, str, dict]] = []
    def one(item: tuple) -> tuple[list[Sample], list[tuple[str, str, str, str, dict]]]:
        app_id, app = item
        samples: list[Sample] = []
        facts: list[tuple[str, str, str, str, dict]] = []
        pack = pack_for(app.pack or app_id)
        from sentinel.packs.endpoints import app_licence, app_version

        if _app_not_set_up(app, ctx.settings):
            # URL still the example value: no poll, no "API unreachable" page; Data readiness says why.
            samples.append(Sample({"sentinel_app": app_id, "reason": "not_configured"}, 1.0, ctx.now, "pack_up_reason"))
            return samples, facts
        try:
            from sentinel.packs.base import ALLOW_PLACEHOLDER_TARGETS

            tok = ALLOW_PLACEHOLDER_TARGETS.set(bool(getattr(ctx.settings, "alert_on_placeholder_endpoints", False)))
            try:
                samples.extend(pack.poll(app, http, get_secret))
            finally:
                ALLOW_PLACEHOLDER_TARGETS.reset(tok)
        except Exception as exc:
            logger.warning("Pack %s poll failed: %s", app_id, exc)
            if reason_class(str(exc)) == "secret_missing":
                # The token secret is not set up yet: not an outage, so no pack_up = 0.
                samples.append(Sample({"sentinel_app": app_id, "reason": "secret_missing"}, 1.0, ctx.now, "pack_up_reason"))
            else:
                # Record the failure so the app's "API unreachable" rule can fire.
                samples.append(Sample({"sentinel_app": app_id}, 0.0, ctx.now, "pack_up", reason=str(exc)[:200]))
        # Version and licence are read separately so one failing call never hides the other.
        try:
            for k, v in app_version(pack, app, http, get_secret).items():
                facts.append((app_id, "version", k, v, {"category": "app"}))
        except Exception as exc:
            logger.warning("Pack %s version failed: %s", app_id, exc)
        try:
            lic = app_licence(pack, app, http, get_secret)
            if lic is not None:
                facts.append(
                    (
                        app_id,
                        "licence",
                        lic.product,
                        str(lic.days_left),
                        {
                            "seats_used": lic.seats_used,
                            "seats_total": lic.seats_total,
                            "source": lic.source,
                            "expires_at": lic.expires_at.isoformat().replace("+00:00", "Z") if lic.expires_at else None,
                        },
                    )
                )
        except Exception as exc:
            logger.warning("Pack %s licence failed: %s", app_id, exc)
        last = _LAST_COUNTS.get(app_id)
        if last is None or (ctx.now - last).total_seconds() >= ctx.settings.app_counts_interval_s:
            _LAST_COUNTS[app_id] = ctx.now
            from sentinel.packs.endpoints import app_counts

            try:
                for k, v in app_counts(pack, app, http, get_secret).items():
                    facts.append((app_id, "count", k, str(int(v)), {}))
                    samples.append(Sample({"sentinel_app": app_id, "kind": k}, float(v), ctx.now, "sentinel_app_count"))
            except Exception as exc:
                logger.warning("Pack %s counts failed: %s", app_id, exc)
        return samples, facts

    # Final plan C3: apps are polled side by side (pack_poll_workers at a time) so one
    # slow or unreachable app no longer holds up the others past the 60 s job timeout.
    with ctx.make_http() as http:
        results = bounded_map(active_apps, one, int(getattr(ctx.settings, "pack_poll_workers", 6)), "pack-poll")
    for app_samples, app_facts in results:
        samples.extend(app_samples)
        facts.extend(app_facts)
    for smp in samples:
        if smp.name == "pack_up":
            # One pack_up series per app for up and down alike. A separate {state="error"}
            # series kept the 0 visible for the 5 min lookback after recovery, so alerts
            # cleared about 10 minutes late. The why stays in pack_up_reason.
            smp.labels.pop("state", None)
    if samples:
        ctx.writer.write(samples)
    if facts and ctx.engine is not None:
        from sqlalchemy.orm import Session

        with Session(ctx.engine) as s:
            for app_id, kind, key, val, detail in facts:
                _upsert_pack_fact(s, app_id, kind, key, val, detail, ctx.now)
            s.commit()

def _backup_status(ctx: JobContext) -> None:
    if ctx.settings.archive_dir is None:
        _mark_not_configured(ctx, "backup_status")
        return
    statuses = check_backups(Path(ctx.settings.archive_dir), ctx.now)
    samples = [
        Sample(
            labels={"target": st.name, "sentinel_component": st.component_id},
            value=1.0 if st.status == "healthy" else 0.0,
            at=ctx.now,
            name="backup_ok",
            reason=st.reason,
        )
        for st in statuses
    ]
    if samples:
        ctx.writer.write(samples)

def _reports(ctx: JobContext) -> None:
    """Render due SLA reports and email them to report_recipients."""
    from sqlalchemy.orm import Session
    from sentinel.alerts.notify import send_email
    from sentinel.api.reports import effective_report_schedules

    recipients = list(ctx.settings.report_recipients or ctx.settings.manager_emails)
    with Session(ctx.engine) as s:
        schedules = effective_report_schedules(s, ctx.settings)
    for sched in schedules:
        if not is_schedule_due(sched, ctx.now):
            continue
        kind = sched.get("kind", "weekly")
        period = ctx.now.strftime("%Y-%m-%d")
        sw = _ctx_switches(ctx)
        active_apps = [
            app_id
            for app_id, app in ctx.inventory_store.current.apps.items()
            if app.enabled and sw.is_on("app", app_id)
        ]
        report = render_report(
            kind,  # type: ignore[arg-type]
            period,
            {"metrics": ctx.metrics, "apps": active_apps},
        )
        if not recipients:
            _mark_not_configured(ctx, "reports")
            continue
        send_email(
            ctx.settings,
            f"SENTINEL {kind} report {period}",
            f"The SENTINEL {kind} report for {period} is attached.",
            recipients,
            attachments=[(f"sentinel-{kind}-{period}.html", report, "text/html")],
        )

def _digest(ctx: JobContext) -> None:
    """Daily digest email to everyone who follows apps (Follow button on an app page)."""
    from sqlalchemy.orm import Session
    from sentinel.alerts.notify import send_email
    from sentinel.api.topology import _fetch_states
    from sentinel.subscriptions import build_digest, recipients_by_email

    if ctx.engine is None:
        return
    inv = ctx.inventory_store.current
    states = _fetch_states(ctx.metrics, ctx.now) if ctx.metrics is not None else {}
    with Session(ctx.engine) as s:
        by_email = recipients_by_email(s, set(inv.apps))
        if not by_email:
            return
        if not ctx.settings.smtp_host:
            _mark_not_configured(ctx, "digest")
            return
        for email, apps in by_email.items():
            body = build_digest(s, inv, states, apps, ctx.now, ctx.settings.public_url)
            send_email(ctx.settings, f"SENTINEL daily digest: {len(apps)} app(s)", body, [email])

def _audit_verify(ctx: JobContext) -> None:
    """Daily tamper-evidence check of the audit_events SHA-256 hash chain."""
    import json
    from sqlalchemy import asc, select
    from sqlalchemy.orm import Session
    from sentinel.api.guardrails import verify_audit_chain
    from sentinel.audit import AuditEvent

    if ctx.engine is None or ctx.writer is None:
        return
    with Session(ctx.engine) as s:
        rows = s.scalars(select(AuditEvent).order_by(asc(AuditEvent.id))).all()
    hashed = [
        {
            "actor": r.actor,
            "action": r.action,
            "target": r.target,
            "detail_json": json.dumps(r.detail or {}, sort_keys=True),
            "at": r.hashed_at or r.at.isoformat().replace("+00:00", "Z"),
            "prev_hash": r.prev_hash or "",
            "row_hash": r.row_hash or "",
        }
        for r in rows
        if r.row_hash
    ]
    ok = 1.0 if (not hashed or verify_audit_chain(hashed)) else 0.0
    ctx.writer.write([Sample({"sentinel_app": "sentinel"}, ok, ctx.now, "sentinel_audit_chain_ok")])


def _s3_check(ctx: JobContext) -> None:
    """Direct read-only S3 binary-store check (skipped while FILL/unset)."""
    from sentinel.collect.pollers.s3 import poll_s3_bucket

    from sentinel.setup_check import is_placeholder

    endpoint = ctx.settings.s3_endpoint_url or ""
    bucket = ctx.settings.s3_bucket or ""
    region = ctx.settings.s3_region or "us-east-1"
    if not endpoint or is_placeholder(endpoint) or not bucket or is_placeholder(bucket):
        _mark_not_configured(ctx, "s3_check")
        return
    raw_cred = get_secret(ctx.settings.s3_secret)
    if ":" not in raw_cred:
        _mark_not_configured(ctx, "s3_check")
        return
    ak, sk = raw_cred.split(":", 1)
    path_style = bool(ctx.settings.s3_path_style)
    with ctx.make_http() as http:
        samples = poll_s3_bucket(endpoint, bucket, region, ak, sk, path_style=path_style, http=http, now=ctx.now)
    if samples and ctx.writer is not None:
        ctx.writer.write(samples)


def _credential_expiry(ctx: JobContext) -> None:
    """Daily expiry scan for app credentials (see ``jobs/credential_jobs.py``)."""
    from sentinel.jobs.credential_jobs import credential_expiry

    credential_expiry(ctx)


def _audit_export(ctx: JobContext) -> None:
    """Export yesterday's audit_events (with hash chain fields) to archive_dir/audit/daily/."""
    from sqlalchemy.orm import Session
    from sentinel.audit import export_audit_day

    if ctx.engine is None or ctx.settings.archive_dir is None:
        return
    day = (ctx.now - timedelta(days=1)).date()
    with Session(ctx.engine) as s:
        export_audit_day(s, day, ctx.settings.archive_dir)


def _series_budget(ctx: JobContext) -> None:
    """Daily VictoriaMetrics TSDB series count check per app (gracefully skipped if unreachable)."""
    if ctx.writer is None or not ctx.settings.victoria_url:
        return
    try:
        with ctx.make_http() as http:
            # focusLabel lists every app; without it VictoriaMetrics returns only the top 10
            # label pairs of the whole store, so most apps were never counted.
            resp = http.get(
                f"{ctx.settings.victoria_url.rstrip('/')}/api/v1/status/tsdb",
                params={"topN": "1000", "focusLabel": "sentinel_app"},
                timeout=10.0,
            )
            if resp.status_code != 200:
                return
            data = (resp.json() or {}).get("data") or {}
    except Exception:
        return
    samples: list[Sample] = []
    limit = float(ctx.settings.series_budget_per_app)
    counts: dict[str, float] = {}
    for entry in data.get("seriesCountByFocusLabelValue") or []:
        app_val = str(entry.get("name") or "")
        if app_val:
            counts[app_val] = float(entry.get("value") or 0)
    if not counts:  # older VictoriaMetrics without focusLabel
        for entry in data.get("seriesCountByLabelValuePair") or []:
            name = str(entry.get("name") or "")
            if name.startswith('sentinel_app="') and name.endswith('"'):
                counts[name[len('sentinel_app="') : -1]] = float(entry.get("value") or 0)
    for app_val, val in sorted(counts.items()):
        samples.append(Sample({"sentinel_app": app_val}, val, ctx.now, "sentinel_series_by_app"))
        samples.append(Sample({"sentinel_app": app_val}, 1.0 if val > limit else 0.0, ctx.now, "sentinel_series_over_budget"))
    if samples:
        ctx.writer.write(samples)


def _verify_fix_runs(ctx: JobContext) -> None:
    """Recovery check after fix actions that have ``verify:`` (final plan E2.1)."""
    if ctx.engine is None:
        return
    from sentinel.actions.verify import check_pending

    check_pending(ctx.engine, ctx.metrics, ctx.settings, ctx.now)


def default_jobs(settings=None) -> list[Job]:
    """Return the standard worker job list."""
    jobs = [
        Job("poll_avi", 60, _poll_avi),
        Job("check_urls", 60, _check_urls),
        Job("discover_k8s_volumes", 900, _discover_k8s_volumes),
        Job("discover_service_map", 900, _discover_service_map),
        Job("poll_nas", 60, _poll_nas),
        Job("poll_packs", 60, _poll_packs),
        Job("s3_check", settings.s3_check_interval_s if settings is not None else 300, _s3_check),
        Job("groups", 60, _groups),
        Job("fleet", 60, _fleet),
        Job("host_changes", 60, _host_changes),
        Job("cve_scan", 86400, _cve_scan, at_utc=dt_time(2, 0)),
        Job("credential_expiry", 86400, _credential_expiry, at_utc=dt_time(2, 30)),
        Job("series_budget", 86400, _series_budget, at_utc=dt_time(3, 15)),
        Job("audit_verify", 86400, _audit_verify, at_utc=dt_time(3, 30)),
        Job("poll_directory", 60, _poll_directory),
        Job("run_checks", 300, _run_checks),
        Job("run_journeys", 60, _run_journeys, timeout_s=900),
        Job("evaluate_status", 60, _evaluate_status, phase=1),
        Job("alerts", 60, _alerts, phase=2),
        Job("correlate", 60, _correlate, phase=3),
        Job("sync_changes", 300, _sync_changes),
        Job("sync_issues", getattr(settings, "issues_sync_interval_s", 900), _sync_issues),
        Job("sync_rota", getattr(settings, "rota_sync_interval_s", 3600), _sync_rota),
        Job("sync_dynatrace", getattr(settings, "dynatrace_sync_interval_s", 300), _sync_dynatrace),
        Job("missed_detections", 86400, _missed_detections, at_utc=dt_time(3, 0)),
        Job("baselines", 86400, _baselines, at_utc=dt_time(2, 0)),
        Job("anomalies", 300, _anomalies),
        Job("anomaly_creep", 3600, _anomaly_creep),
        Job("change_points", 900, _change_points),
        Job("log_patterns", 600, _log_patterns),
        Job("log_anomalies", 300, _log_anomalies),
        Job("slo_burn", 300, _slo_burn),
        Job("db_queries", 300, _run_db_queries, timeout_s=120),
        Job("backup_status", 3600, _backup_status),
        Job("reports", 60, _reports),
        Job("digest", 86400, _digest, at_utc=dt_time(3, 0)),
        Job("send_pending_incidents", 120, _send_pending_incidents),
        Job("archive_logs", 86400, _archive_logs, at_utc=dt_time(0, 15), timeout_s=3600),
        Job("audit_export", 86400, _audit_export, at_utc=dt_time(0, 45)),
        Job("purge_history", 86400, _purge_history, at_utc=dt_time(1, 30), timeout_s=1800),
        Job("stuck_runs", 300, _stuck_runs),
        Job("verify_fix_runs", 60, _verify_fix_runs),
        Job("escalate_alerts", 60, _escalate_alerts, phase=3),
        Job("reload_inventory", 60, _reload_inventory),
        Job("gateway_config", 60, _gateway_config, timeout_s=200, every_node=True),
    ]
    if settings is not None and getattr(settings, "demo_env", False):
        from sentinel.demo.feed import demo_feed

        jobs.append(Job("demo_feed", getattr(settings, "demo_feed_interval_s", 60), demo_feed))
    return jobs
