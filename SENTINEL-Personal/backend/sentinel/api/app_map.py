"""API endpoints for per-application dependency maps and the estate-wide graph."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertRow
from sentinel.alerts.routing import resolve_runbook
from sentinel.api.cache import cached_view
from sentinel.api.hosts import _all_host_rows
from sentinel.api.topology import _raw_states, apply_switches, mark_stale
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.correlate.engine import ProblemRow
from sentinel.db import get_session
from sentinel.envscope import request_scopes
from sentinel.inventory.appmap import build_app_map, build_estate_graph
from sentinel.inventory.depmap import cached_dependency_map
from sentinel.inventory.links import load_links
from sentinel.itsm.models import changes_between
from sentinel.maintenance import MaintenanceWindow, MaintenanceWindowRow, active_windows, is_in_maintenance
from sentinel.predict.store import AnomalyRow
from sentinel.stores.metrics import StoreUnavailable
from sentinel.switches import switches_for_request

router = APIRouter(tags=["app-map"])

_AT_OFFSETS: dict[str, timedelta] = {
    "now": timedelta(0),
    "1h": timedelta(hours=1),
    "6h": timedelta(hours=6),
    "24h": timedelta(hours=24),
}


def _fetch_states_safe(
    request: Request,
    user: SessionUser,
    ref_time: datetime,
    *,
    historical: bool = False,
) -> tuple[dict[str, Any], bool]:
    """Fetch component + host states at `ref_time`, returning `(states, degraded)` without raising on StoreUnavailable."""
    degraded = False
    try:
        if historical:
            try:
                raw = _raw_states(request.app.state.metrics, at=ref_time)
            except TypeError:
                raw = _raw_states(request.app.state.metrics)
        else:
            raw = _raw_states(request.app.state.metrics)
        states: dict[str, Any] = dict(mark_stale(dict(raw), ref_time))
        states = dict(apply_switches(states, request.app.state.inventory_store.current, switches_for_request(request)))
    except StoreUnavailable:
        states = {}
        degraded = True

    if not degraded:
        try:
            host_rows_fn = getattr(_all_host_rows, "__wrapped__", _all_host_rows)
            for row in host_rows_fn(request, user):
                hname = str(row.get("host") or "").strip().lower()
                if hname:
                    states[f"host:{hname}"] = SimpleNamespace(status=row.get("status") or "no_data")
        except StoreUnavailable:
            degraded = True

    return states, degraded


def _add_shared_states(request: Request, session: Session, states: dict[str, Any], ref_time: datetime, *, historical: bool) -> None:
    """Put a status for every shared item into ``states`` (see inventory/shared_status.py)."""
    from sentinel.alerts.engine import AlertRow
    from sentinel.inventory.shared_status import read_shared_checks, shared_states

    inv = request.app.state.inventory_store.current
    up: dict[str, float] = {}
    not_ready: dict[str, str] = {}
    if not historical:
        try:
            up, not_ready = read_shared_checks(request.app.state.metrics)
        except StoreUnavailable:
            pass
    rows = session.execute(
        select(AlertRow.component_id, AlertRow.severity).where(
            AlertRow.component_id.like("shared/%"),
            AlertRow.started_at <= ref_time,
            or_(AlertRow.ended_at.is_(None), AlertRow.ended_at > ref_time),
        )
    ).all()
    for nid, st in shared_states(inv, states, up=up, not_ready=not_ready, alerts=[(r[0], r[1]) for r in rows]).items():
        states[nid] = st


def _collect_overlays(
    inv,
    states: dict[str, Any],
    session: Session,
    app_id: str,
    ref_time: datetime,
    *,
    historical: bool = False,
    lookback_days: int = 7,
) -> dict[str, dict[str, Any]]:
    overlays: dict[str, dict[str, Any]] = {}
    cutoff_24h = ref_time - timedelta(hours=24)

    for cid, st in states.items():
        overlays.setdefault(cid, {})["status"] = str(getattr(st, "status", "no_data"))

    # B5: Changes in [ref_time - 24h, ref_time] matched against app CI, component CIs, and hosts
    recent_changes = session.execute(changes_between(cutoff_24h, ref_time)).scalars().all()
    changed_cis = {c.ci.strip().lower() for c in recent_changes if getattr(c, "ci", None)}
    app_file = inv.apps.get(app_id)
    if app_file:
        if getattr(app_file, "snow_ci", None) and app_file.snow_ci.strip().lower() in changed_cis:
            overlays.setdefault(f"app:{app_id}", {})["changed_24h"] = True
        for comp in app_file.components:
            comp_ci = getattr(comp, "snow_ci", None)
            if comp_ci and comp_ci.strip().lower() in changed_cis:
                overlays.setdefault(f"{app_id}/{comp.id}", {})["changed_24h"] = True
            for h in comp.hosts:
                hl = h.strip().lower()
                if hl in changed_cis:
                    overlays.setdefault(f"host:{hl}", {})["changed_24h"] = True
        for ng in app_file.node_groups:
            for h in ng.hosts:
                hl = h.strip().lower()
                if hl in changed_cis:
                    overlays.setdefault(f"host:{hl}", {})["changed_24h"] = True

    # B5: Active maintenance windows at ref_time
    manual_rows = session.execute(
        select(MaintenanceWindowRow).where(
            MaintenanceWindowRow.start <= ref_time,
            or_(MaintenanceWindowRow.end.is_(None), MaintenanceWindowRow.end >= ref_time),
        )
    ).scalars().all()
    manual_windows = [
        MaintenanceWindow(id=r.id, scope=r.scope or {}, start=r.start, end=r.end, reason=r.reason, created_by=r.created_by)
        for r in manual_rows
    ]
    maint_windows = active_windows(ref_time, inv, manual=manual_windows)
    if maint_windows and app_file:
        if any(is_in_maintenance(f"{app_id}/{c.id}", maint_windows) for c in app_file.components):
            overlays.setdefault(f"app:{app_id}", {})["maintenance"] = True
        for comp in app_file.components:
            cid = f"{app_id}/{comp.id}"
            if is_in_maintenance(cid, maint_windows):
                overlays.setdefault(cid, {})["maintenance"] = True

    # B3: Anomalies active at ref_time
    open_anoms = session.execute(
        select(AnomalyRow).where(
            AnomalyRow.app == app_id,
            AnomalyRow.started <= ref_time,
            or_(AnomalyRow.ended.is_(None), AnomalyRow.ended > ref_time),
        )
    ).scalars().all()
    for an in open_anoms:
        overlays.setdefault(f"app:{app_id}", {})["anomaly"] = True
        if an.entity:
            overlays.setdefault(an.entity, {})["anomaly"] = True

    # B3: Problems open at ref_time
    if historical:
        # Open problems, plus closed ones that started in SENTINEL_MAP_HISTORY_LOOKBACK_DAYS: whether a closed
        # problem was still active at ref_time comes from its alerts (ProblemRow has no end time).
        prob_filter = or_(
            ProblemRow.status == "open",
            ProblemRow.started_at >= ref_time - timedelta(days=lookback_days),
        )
    else:
        prob_filter = ProblemRow.status == "open"
    # Oldest first, so when several problems touch the app the newest one is shown (was row order).
    probs = session.execute(
        select(ProblemRow)
        .where(ProblemRow.started_at <= ref_time, prob_filter)
        .order_by(ProblemRow.started_at, ProblemRow.id)
    ).scalars().all()
    alert_ids = sorted({aid for pr in probs if historical and pr.status != "open" for aid in (pr.alerts or [])})
    alert_end: dict[str, Any] = {}
    for i in range(0, len(alert_ids), 500):  # one query per 500 ids, not one per problem
        for aid, ended in session.execute(
            select(AlertRow.id, AlertRow.ended_at).where(AlertRow.id.in_(alert_ids[i : i + 500]))
        ).all():
            alert_end[aid] = ended
    for pr in probs:
        is_active = pr.status == "open"
        if not is_active and historical and pr.alerts:
            is_active = any(
                aid in alert_end and (alert_end[aid] is None or alert_end[aid] > ref_time) for aid in pr.alerts
            )
        if not is_active:
            continue

        if pr.root:
            overlays.setdefault(pr.root, {})["problem"] = {
                "id": pr.id,
                "role": "root",
                "affected_apps": pr.affected_apps or [],
            }
        for aff in (pr.affected_apps or []):
            if str(aff).removeprefix("app:") == app_id:
                overlays.setdefault(f"app:{app_id}", {})["problem"] = {"id": pr.id, "role": "affected"}

    return overlays


@router.get("/api/apps/{app_id}/map")
@cached_view(15.0)
def get_app_map(
    app_id: str,
    request: Request,
    at: Literal["now", "1h", "6h", "24h"] = Query(default="now"),
    expand: str | None = Query(default=None),
    session: Session = Depends(get_session),
    user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict[str, Any]:
    scope, everything = request_scopes(request)
    if app_id not in everything.apps:
        raise HTTPException(status_code=404, detail=f"Unknown application '{app_id}'")
    if not scope.has_app(app_id):
        raise HTTPException(status_code=404, detail="Application is in the other environment")

    inv = request.app.state.inventory_store.current
    now = datetime.now(timezone.utc)
    links = load_links(session, now)
    dep_map = cached_dependency_map(inv, links)
    offset = _AT_OFFSETS[at]
    ref_time = now - offset
    historical = at != "now"
    states, degraded = _fetch_states_safe(request, user, ref_time, historical=historical)
    _add_shared_states(request, session, states, ref_time, historical=historical)
    overlays = _collect_overlays(
        inv,
        states,
        session,
        app_id,
        ref_time,
        historical=historical,
        lookback_days=int(getattr(request.app.state.settings, "map_history_lookback_days", 7)),
    )
    payload = build_app_map(inv, dep_map, app_id, states, ref_time, expand=expand, overlays=overlays)
    for n in payload.get("nodes", []):
        if n.get("kind") in ("app", "component"):
            rb = resolve_runbook(None, str(n["id"]), inv)
            if rb:
                n["runbook_url"] = rb
    payload["at"] = at
    payload["as_of"] = ref_time.isoformat().replace("+00:00", "Z")
    payload["generated_at"] = now.isoformat().replace("+00:00", "Z")
    payload["degraded"] = degraded
    if degraded:
        payload["degraded_reason"] = "metrics store unavailable"
    return payload


@router.get("/api/estate/graph")
@cached_view(15.0)
def get_estate_graph(
    request: Request,
    session: Session = Depends(get_session),
    user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict[str, Any]:
    scope, _everything = request_scopes(request)
    inv = request.app.state.inventory_store.current
    now = datetime.now(timezone.utc)
    links = load_links(session, now)
    dep_map = cached_dependency_map(inv, links)
    states, degraded = _fetch_states_safe(request, user, now)
    _add_shared_states(request, session, states, now, historical=False)
    open_probs = session.execute(
        select(ProblemRow).where(ProblemRow.status == "open")
    ).scalars().all()
    graph = build_estate_graph(inv, dep_map, states, open_probs)
    graph["apps"] = [a for a in graph["apps"] if scope.has_app(a["app"])]
    graph["spof_threshold"] = int(getattr(getattr(inv, "correlation", None), "spof_threshold", 5))
    graph["generated_at"] = now.isoformat().replace("+00:00", "Z")
    graph["degraded"] = degraded
    if degraded:
        graph["degraded_reason"] = "metrics store unavailable"
    return graph
