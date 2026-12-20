"""Correlation and ServiceNow jobs: problems, incident requests and change sync."""
from datetime import datetime, timedelta, timezone
import logging
import uuid

from sentinel.alerts.engine import Alert, AlertRow
from sentinel.approvals.requests import RequestRow
from sentinel.changes_store import HostChange, HostChangeRow
from sentinel.correlate.drafts import draft_incidents
from sentinel.correlate.engine import Candidate, Problem, ProblemRow, correlate
from sentinel.correlate.missed import find_missed, record_missed
from sentinel.correlate.tuning import calibrated_confidence, calibration_table, verdict_rows
from sentinel.inventory.depmap import build_dependency_map
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.links import load_links
from sentinel.itsm.models import Change, ChangeRow, changes_between
from sentinel.itsm.servicenow import ServiceNow
from sentinel.secrets import get_secret
from sentinel.worker import JobContext

from sentinel.jobs.common import _ctx_switches, _mark_not_configured, _tag_comp  # noqa: F401

logger = logging.getLogger(__name__)


def _get_snow(ctx: JobContext) -> ServiceNow | None:
    if ctx.snow is not None:
        return ctx.snow
    if not ctx.settings.servicenow_url:
        return None
    return ServiceNow(
        ctx.settings.servicenow_url,
        get_secret(ctx.settings.servicenow_user_secret),
        get_secret(ctx.settings.servicenow_password_secret),
    )

def _problem_from_row(row) -> Problem:
    """Rebuild an open problem so correlation keeps its id instead of opening a duplicate."""
    return Problem(
        id=row.id,
        status=row.status,
        root=row.root,
        layer=row.layer,
        confidence=row.confidence,
        candidates=[
            Candidate(component_id=c.get("component_id", ""), score=c.get("score", 0.0), reasons=c.get("reasons", []))
            for c in (row.candidates or [])
        ],
        affected_components=list(row.affected_components or []),
        affected_apps=list(row.affected_apps or []),
        at_risk_apps=list(row.at_risk_apps or []),
        started_at=row.started_at,
        likely_change=row.likely_change,
        alerts=list(row.alerts or []),
        folded_alerts=row.folded_alerts or 0,
        verdict=row.verdict,
    )

def _recent_host_changes(session, since) -> list[HostChange]:
    """Watched-file changes reported by sentinel-probe since ``since``."""
    from sqlalchemy import select

    rows = session.scalars(select(HostChangeRow).where(HostChangeRow.at >= since)).all()
    return [
        HostChange(host=r.host, app=r.app, component=r.component, path=r.path, change=r.change, at=r.at)
        for r in rows
    ]


_BASELINE_CACHE: dict[str, tuple[float, dict[str, float]]] = {}
_BASELINE_TTL_S = 3600.0


def _by_label(samples, *labels: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for s in samples:
        key = next((s.labels.get(lb) for lb in labels if s.labels.get(lb)), None)
        if key:
            out[key] = float(s.value)
    return out


def _cached_baseline(metrics, query: str, labels: tuple[str, ...], now_ts: float) -> dict[str, float]:
    hit = _BASELINE_CACHE.get(query)
    if hit and now_ts - hit[0] < _BASELINE_TTL_S:
        return hit[1]
    vals = _by_label(metrics.instant(query), *labels)
    _BASELINE_CACHE[query] = (now_ts, vals)
    return vals


def _vip_local_stats(ctx: JobContext, inv, dep_map) -> dict[str, dict[str, float]]:
    """VIP vs localhost response times per avi_vs component, for the vip_vs_local rule.

    VIP: Avi's response time for the virtual service. Local: sentinel-probe's localhost
    check on the servers behind it (pool members from Avi discovery, else the servers of the
    components the VIP fronts). p95 over 15 min against the 7-day median (cached 1 hour).
    """
    from sentinel.inventory.depmap import avi_node, host_node
    from sentinel.stores.metrics import StoreUnavailable

    avi_comps = {cid: c for cid, c in inv.components.items() if c.kind == "avi_vs" and c.enabled}
    if not avi_comps or ctx.metrics is None:
        return {}
    now_ts = ctx.now.timestamp()
    try:
        vip_p95 = _by_label(ctx.metrics.instant(
            "max by (sentinel_component) (quantile_over_time(0.95, avi_vs_response_ms[15m]))"), "sentinel_component")
        vip_base = _cached_baseline(ctx.metrics, "max by (sentinel_component) (quantile_over_time(0.5, avi_vs_response_ms[7d]))",
                                    ("sentinel_component",), now_ts)
        loc_p95 = _by_label(ctx.metrics.instant(
            "max by (host, host_name) (quantile_over_time(0.95, sentinel_probe_localhost_ms[15m]))"), "host", "host_name")
        loc_base = _cached_baseline(ctx.metrics, "max by (host, host_name) (quantile_over_time(0.5, sentinel_probe_localhost_ms[7d]))",
                                    ("host", "host_name"), now_ts)
    except StoreUnavailable:
        return {}

    out: dict[str, dict[str, float]] = {}
    for cid, comp in avi_comps.items():
        if cid not in vip_p95 or cid not in vip_base:
            continue
        hosts: set[str] = set()
        for vs in (comp.hosts or [comp.name]):
            hosts |= {n[5:] for n in dep_map.direct_needs(avi_node(vs)) if n.startswith("host:")}
        if not hosts:  # no pool discovery: the servers of the components this VIP fronts
            app = cid.split("/", 1)[0]
            for other in inv.apps[app].components if app in inv.apps else []:
                if cid in other.depends_on:
                    hosts |= {h.lower() for h in other.hosts}
        lp = [loc_p95[h] for h in loc_p95 if host_node(h)[5:] in hosts]
        lb = [loc_base[h] for h in loc_base if host_node(h)[5:] in hosts]
        if not lp or not lb:
            continue
        out[cid] = {
            "vip_p95_ms": vip_p95[cid], "vip_baseline_ms": vip_base[cid],
            "local_p95_ms": max(lp), "local_baseline_ms": max(lb),
        }
    return out


def _k8s_mount_events(ctx: JobContext, inv, dep_map, since) -> list[dict]:
    """Kubernetes FailedMount / ProvisioningFailed events, each tied to the shared NAS filer
    behind the volume (namespace -> discovered NFS mount -> export -> nas_share -> shared filer)."""
    if ctx.log_store is None:
        return []
    from sentinel.inventory.depmap import k8s_node
    from sentinel.stores.logs import LogQuery

    clusters = {c.cluster_name or cid: cid for cid, c in inv.components.items() if c.kind == "k8s_cluster"}
    filer_of_export: dict[str, str] = {}
    for ln in dep_map.links:
        if ln.kind != "exports":
            continue
        comp = inv.components.get(ln.src)
        for dep in comp.depends_on if comp else []:
            sid = dep.split("/", 1)[1] if dep.startswith("shared/") else ""
            if sid in inv.shared and inv.shared[sid].kind == "nas_filer":
                filer_of_export[ln.dst] = sid
    if not filer_of_export:
        return []

    events: list[dict] = []
    for reason in ("FailedMount", "ProvisioningFailed"):
        try:
            lines = ctx.log_store.search(LogQuery(start=since, end=ctx.now, text=reason, limit=200))
        except Exception as exc:
            logger.warning("K8s mount events not read: %s", exc)
            return events
        for line in lines:
            attrs = line.attributes or {}
            if str(attrs.get("reason", reason)) != reason:
                continue
            ns = str(attrs.get("namespace") or "")
            cluster = str(attrs.get("cluster") or attrs.get("k8s.cluster.name") or "")
            names = [cluster] if cluster else list(clusters)
            for cl in names:
                for nas in dep_map.direct_needs(k8s_node(cl, ns)):
                    if nas in filer_of_export:
                        events.append({"namespace": ns, "reason": reason, "nas_shared": filer_of_export[nas], "at": line.at})
    return events


def _slow_shared_items(open_alerts: list[Alert], inv) -> tuple[set[str], set[str], set[str]]:
    """Shared LDAP, NAS, and SSO items that have an open alert of their own."""
    ldap: set[str] = set()
    nas: set[str] = set()
    sso: set[str] = set()
    for a in open_alerts:
        if not a.component_id.startswith("shared/"):
            continue
        sid = a.component_id.split("/", 1)[1]
        item = inv.shared.get(sid)
        if item is None:
            continue
        if item.kind == "ldap":
            ldap.add(sid)
        elif item.kind == "nas_filer":
            nas.add(sid)
        elif item.kind == "sso":
            sso.add(sid)
    return ldap, nas, sso


def _correlate(ctx: JobContext) -> None:
    if ctx.engine is None:
        return
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    inv = ctx.inventory_store.current
    graph = DependencyGraph(inv)
    cfg = inv.correlation
    with Session(ctx.engine) as s:
        open_alerts = [
            Alert(
                id=r.id,
                rule_id=r.rule_id,
                component_id=r.component_id,
                started_at=r.started_at,
                ended_at=r.ended_at,
                severity=r.severity,  # type: ignore[arg-type]
                last_value=r.last_value,
            )
            # stg_demo sample alerts and problems (demo-*) are left alone.
            for r in s.scalars(select(AlertRow).where(AlertRow.ended_at.is_(None), ~AlertRow.id.like("demo-%"))).all()
        ]
        first_alert = min((a.started_at for a in open_alerts), default=ctx.now)
        change_since = first_alert - timedelta(minutes=cfg.change_lookback_minutes)
        changes = [
            Change(
                number=c.number,
                ci=c.ci,
                short_description=c.short_description,
                state=c.state,
                planned_start=c.planned_start,
                planned_end=c.planned_end,
                actual_start=c.actual_start,
                actual_end=c.actual_end,
                closed_at=c.closed_at,
            )
            # The change rule looks back change_lookback_minutes (correlation.yaml) from the first alert.
            for c in s.scalars(changes_between(change_since, ctx.now)).all()
        ]
        open_rows = s.scalars(
            select(ProblemRow).where(ProblemRow.status == "open", ~ProblemRow.id.like("demo-%"))
        ).all()
        existing = [_problem_from_row(r) for r in open_rows]
        dep_map = build_dependency_map(inv, load_links(s, ctx.now), now=ctx.now, max_age_days=cfg.link_max_age_days)
        host_changes = _recent_host_changes(s, first_alert - timedelta(minutes=cfg.host_change_lookback_minutes))
        ldap_slow, nas_slow, sso_slow = _slow_shared_items(open_alerts, inv)
        problems = correlate(
            open_alerts, graph, changes, ctx.now, inventory=inv, existing=existing, switches=_ctx_switches(ctx),
            host_changes=host_changes, ldap_slow_shared=ldap_slow, nas_slow_shared=nas_slow, sso_slow_shared=sso_slow,
            vip_local_stats=_vip_local_stats(ctx, inv, dep_map) if open_alerts else None,
            k8s_events=_k8s_mount_events(ctx, inv, dep_map, first_alert - timedelta(minutes=cfg.group_window_minutes))
            if open_alerts else None,
            dep_map=dep_map, settings=cfg,
        )
        if not open_alerts:
            # Every alert has cleared, so every open problem is over.
            for r in open_rows:
                r.status = "resolved"
            s.commit()
            return
        # Once operators have judged enough problems, confidence is the share that was right
        # for problems with the same number of reasons (see sentinel/correlate/tuning.py).
        calib = calibration_table(verdict_rows(s, ctx.now))
        if calib:
            for prob in problems:
                prob.confidence = calibrated_confidence(calib, len(prob.candidates[0].reasons), prob.confidence)
        live_ids = {p.id for p in problems}
        for r in open_rows:
            if r.id not in live_ids:
                r.status = "resolved"
        # A request can only exist for a problem that was already open, and it was raised
        # after that problem started, so only requests from that time on need checking.
        oldest_open = min((r.started_at for r in open_rows), default=None)
        existing_reqs = (
            s.scalars(
                select(RequestRow).where(
                    RequestRow.kind == "incident",
                    RequestRow.created_at >= oldest_open - timedelta(days=1),
                )
            ).all()
            if oldest_open is not None
            else []
        )
        known_pids = {str((r.subject or {}).get("problem_id", "")) for r in existing_reqs}
        new_cards: list[tuple[str, str, str]] = []

        for prob in problems:
            row = s.get(ProblemRow, prob.id)
            cands = [{"component_id": c.component_id, "score": c.score, "reasons": c.reasons} for c in prob.candidates]
            if row is None:
                s.add(
                    ProblemRow(
                        id=prob.id,
                        status=prob.status,
                        root=prob.root,
                        layer=prob.layer,
                        confidence=prob.confidence,
                        candidates=cands,
                        affected_components=prob.affected_components,
                        affected_apps=prob.affected_apps,
                        at_risk_apps=prob.at_risk_apps,
                        started_at=prob.started_at,
                        likely_change=prob.likely_change,
                        alerts=prob.alerts,
                        folded_alerts=prob.folded_alerts,
                    )
                )
            else:
                row.status = prob.status
                row.confidence = prob.confidence
                row.candidates = cands
                row.affected_components = prob.affected_components
                row.affected_apps = prob.affected_apps
                row.at_risk_apps = prob.at_risk_apps
                row.alerts = prob.alerts
                row.folded_alerts = prob.folded_alerts

            if prob.status == "open" and prob.id not in known_pids:
                priority = 1 if len(prob.affected_apps) > 1 else 2
                internal_draft, owner_draft = draft_incidents(
                    prob,
                    inv,
                    logs=[],
                    snapshot_png=None,
                    internal_group=ctx.settings.internal_assignment_group,
                )
                new_req_id = str(uuid.uuid4())
                new_cards.append((new_req_id, internal_draft.short_description, str(prob.root)))
                s.add(
                    RequestRow(
                        id=new_req_id,
                        kind="incident",
                        subject={
                            "problem_id": prob.id,
                            "component_id": prob.root,
                            "cmdb_ci": internal_draft.cmdb_ci,
                            "short_description": internal_draft.short_description,
                            "internal": {
                                "short_description": internal_draft.short_description,
                                "description": internal_draft.description,
                                "assignment_group": internal_draft.assignment_group,
                                "cmdb_ci": internal_draft.cmdb_ci,
                                "priority": internal_draft.priority,
                            },
                            "owner": {
                                "short_description": owner_draft.short_description,
                                "description": owner_draft.description,
                                "assignment_group": owner_draft.assignment_group,
                                "cmdb_ci": owner_draft.cmdb_ci,
                                "priority": owner_draft.priority,
                            },
                        },
                        priority=priority,
                        risk="normal",
                        requested_by="sentinel-correlate",
                        state="pending",
                    )
                )
                known_pids.add(prob.id)
        s.commit()
    if new_cards and getattr(ctx.settings, "chatops_enabled", False):
        from sentinel.api.actions import _post_approval_card

        for rid, summary, root in new_cards:
            _post_approval_card(ctx.settings, rid, "incident", summary, root)


def _sync_changes(ctx: JobContext) -> None:
    snow = _get_snow(ctx)
    if snow is None:
        _mark_not_configured(ctx, "sync_changes")
        return
    if ctx.engine is None:
        return
    cis = sorted(
        {a.snow_ci for a in ctx.inventory_store.current.apps.values() if a.snow_ci}
        | {c.snow_ci for c in ctx.inventory_store.current.components.values() if c.snow_ci}
        | {x.snow_ci for x in ctx.inventory_store.current.shared.values() if getattr(x, "snow_ci", None)}
    )
    from sentinel.settings_store import SettingRow
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    with Session(ctx.engine) as s:
        sync_row = s.scalars(select(SettingRow).where(SettingRow.section == "snow.changes.last_sync")).first()
        has_rows = s.scalars(select(ChangeRow.number).limit(1)).first() is not None
        last_at_str = (sync_row.data or {}).get("at") if sync_row else None
        if last_at_str and has_rows:
            last_dt = datetime.fromisoformat(last_at_str)
            start = (last_dt if last_dt.tzinfo else last_dt.replace(tzinfo=timezone.utc)) - timedelta(minutes=10)
        else:
            start = ctx.now - timedelta(days=90)

    items = snow.changes(cis, start, ctx.now + timedelta(days=7))
    with Session(ctx.engine) as s:
        for ch in items:
            row = s.get(ChangeRow, ch.number)
            if row is None:
                s.add(
                    ChangeRow(
                        number=ch.number,
                        ci=ch.ci,
                        short_description=ch.short_description,
                        state=ch.state,
                        planned_start=ch.planned_start,
                        planned_end=ch.planned_end,
                        actual_start=ch.actual_start,
                        actual_end=ch.actual_end,
                        closed_at=ch.closed_at,
                    )
                )
            else:
                row.ci = ch.ci
                row.short_description = ch.short_description
                row.state = ch.state
                row.planned_start = ch.planned_start
                row.planned_end = ch.planned_end
                row.actual_start = ch.actual_start
                row.actual_end = ch.actual_end
                row.closed_at = ch.closed_at
        sync_row = s.scalars(select(SettingRow).where(SettingRow.section == "snow.changes.last_sync")).first()
        if sync_row is None:
            s.add(SettingRow(section="snow.changes.last_sync", data={"at": ctx.now.isoformat()}))
        else:
            sync_row.data = {"at": ctx.now.isoformat()}
        s.commit()

def _missed_detections(ctx: JobContext) -> None:
    """Daily: ServiceNow incidents of the last day on monitored CIs that no problem matched."""
    snow = _get_snow(ctx)
    if snow is None:
        _mark_not_configured(ctx, "missed_detections")
        return
    if ctx.engine is None:
        return
    from sentinel.correlate.missed import ci_owners
    from sqlalchemy.orm import Session

    inv = ctx.inventory_store.current
    cis = sorted(ci_owners(inv))
    if not cis:
        _mark_not_configured(ctx, "missed_detections")
        return
    # Incidents up to 30 min old may still get a problem, so the window ends 30 min ago.
    end = ctx.now - timedelta(minutes=30)
    incidents = snow.incidents(cis, end - timedelta(days=1), end)
    with Session(ctx.engine) as s:
        added = record_missed(s, find_missed(s, incidents, inv, ctx.now))
    if added:
        logger.info("missed_detections: %d incident(s) with no SENTINEL problem", added)


def _send_pending_incidents(ctx: JobContext) -> None:
    snow = _get_snow(ctx)
    if snow is None:
        _mark_not_configured(ctx, "send_pending_incidents")
        return
    try:
        from sentinel.jobs.incidents import send_pending_incidents

        send_pending_incidents(ctx)
    except ImportError:
        return
