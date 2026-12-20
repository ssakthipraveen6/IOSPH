"""Estate-wide overview API (GET /api/estate)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.api.problems import problem_priority
from sentinel.envscope import request_scope
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.correlate.engine import ProblemRow
from sentinel.db import get_session
from sentinel.health.groups import evaluate_group_health
from sentinel.health.rollup import CODE_TO_STATUS, DOWN_KIND_METRIC, ComponentState, apply_switches, app_status, refine_down
from sentinel.packs.base import pack_for
from sentinel.packs.facts import PackFactRow
from sentinel.stores.metrics import MetricsClient, StoreUnavailable, call_instant_by_name
from sentinel.switches import switches_for_request

router = APIRouter(prefix="/api/estate", tags=["estate"])
entity_router = APIRouter(prefix="/api/entity", tags=["entity"])

_CODE_TO_STATUS = CODE_TO_STATUS


@router.get("")
@cached_view(15.0)
def get_estate(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    inv = request.app.state.inventory_store.current
    metrics: MetricsClient = request.app.state.metrics
    sw = switches_for_request(request)
    now = datetime.now(timezone.utc)

    # Single query across all apps
    comp_states: dict[str, ComponentState] = {}
    group_online: dict[tuple[str, str], int] = {}
    try:
        by_name = call_instant_by_name(metrics, ["sentinel_component_status", "sentinel_group_members", DOWN_KIND_METRIC])
        for s in by_name.get("sentinel_component_status", []):
            cid = s.labels.get("sentinel_component")
            if cid:
                st = _CODE_TO_STATUS.get(int(s.value), "no_data")
                comp_states[cid] = ComponentState(component_id=cid, status=st, last_seen=s.at)
        for s in by_name.get("sentinel_group_members", []):
            app_id = s.labels.get("sentinel_app")
            grp_id = s.labels.get("group")
            if app_id and grp_id and s.labels.get("state") in ("online", "busy", "idle"):
                key = (app_id, grp_id)
                group_online[key] = group_online.get(key, 0) + int(s.value)
        comp_states = refine_down(comp_states, by_name.get(DOWN_KIND_METRIC, []))
    except StoreUnavailable:
        pass

    comp_states = apply_switches(comp_states, inv, sw)

    # Open problems from DB
    open_problems_by_app: dict[str, int] = {}
    problems_by_priority = {"P1": 0, "P2": 0, "P3": 0, "P4": 0}
    scope = request_scope(request)
    for prob in session.scalars(select(ProblemRow).where(ProblemRow.status == "open")).all():
        if not scope.has_problem(prob.root, prob.affected_components):
            continue
        prio = problem_priority(prob.affected_apps)
        problems_by_priority[prio] += 1
        for app_ref in prob.affected_apps:
            aid = app_ref.split(":", 1)[1] if ":" in app_ref else app_ref
            open_problems_by_app[aid] = open_problems_by_app.get(aid, 0) + 1

    # Next expiry per app from PackFactRow
    next_expiry_by_app: dict[str, int] = {}
    for fact in session.scalars(select(PackFactRow).where(PackFactRow.kind.in_(["licence", "cert"]))).all():
        if not scope.has_home_app(fact.app):
            continue
        try:
            days = int(fact.value)
        except (TypeError, ValueError):
            continue
        prev = next_expiry_by_app.get(fact.app)
        if prev is None or days < prev:
            next_expiry_by_app[fact.app] = days

    apps_out: list[dict[str, Any]] = []
    total_servers = 0
    total_agents_online = 0
    total_agents_expected = 0

    for app_id, app in sorted(inv.apps.items()):
        health = app_status(app_id, comp_states, inv, switches=sw)
        for comp in app.components:
            if comp.kind == "server":
                total_servers += max(1, len(comp.hosts))

        groups_out: list[dict[str, Any]] = []
        for grp in app.node_groups:
            if not grp.enabled or not sw.is_on("group", f"{app_id}/{grp.id}"):
                # Shown as switched off; not counted in the agent totals.
                groups_out.append(
                    {"id": grp.id, "name": grp.name, "expected": grp.expected_count, "online": None, "status": "disabled"}
                )
                continue
            online = group_online.get((app_id, grp.id))
            gh = evaluate_group_health(grp.expected_count, online, grp.warn_below_pct, grp.crit_below_pct)
            total_agents_expected += grp.expected_count
            if online is not None:
                total_agents_online += online
            groups_out.append(
                {
                    "id": grp.id,
                    "name": grp.name,
                    "expected": grp.expected_count,
                    "online": online,
                    "status": gh.status,
                }
            )

        pack = pack_for(app.pack or app_id)
        pinned = [
            {"id": s.id, "title": s.title, "status": "no_data" if health.status != "disabled" else "disabled"}
            for s in pack.key_signals(app)
            if s.pinned and sw.is_on("signal", f"{app_id}/{s.id}")
        ][:3]

        apps_out.append(
            {
                "app": app_id,
                "name": app.name,
                "category": app.category,
                "regions": list(app.regions) or ([app.region] if app.region else []),
                "status": health.status,
                "components": health.counts,
                "node_groups": groups_out,
                "pinned_signals": pinned,
                "open_problems": open_problems_by_app.get(app_id, 0),
                "next_expiry_days": next_expiry_by_app.get(app_id),
            }
        )

    return {
        "generated_at": now.isoformat(),
        "totals": {
            "apps": len(inv.apps),
            "servers": total_servers,
            "agents_online": total_agents_online,
            "agents_expected": total_agents_expected,
            "problems_by_priority": problems_by_priority,
        },
        "apps": apps_out,
    }


@router.get("/map")
@cached_view(15.0)
def get_estate_map(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    """God's View estate map: apps, components, shared infra, health, open anomalies & problems."""
    from sentinel.api.topology import _fetch_states
    from sentinel.predict.store import AnomalyRow

    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    now = datetime.now(timezone.utc)
    inv = store.current
    sw = switches_for_request(request)

    comp_states = _fetch_states(metrics, now)
    open_anoms = session.scalars(select(AnomalyRow).where(AnomalyRow.ended.is_(None))).all()
    rank = {"low": 1, "medium": 2, "high": 3}
    anom_by_app: dict[str, list[AnomalyRow]] = {}
    for a in open_anoms:
        anom_by_app.setdefault(a.app, []).append(a)

    open_probs = session.scalars(select(ProblemRow).where(ProblemRow.status == "open")).all()
    prob_by_app: dict[str, int] = {}
    for p in open_probs:
        for app_id in getattr(p, "affected_apps", None) or []:
            prob_by_app[app_id] = prob_by_app.get(app_id, 0) + 1

    apps_map = []
    for app_id, app in sorted(inv.apps.items()):
        health = app_status(app_id, comp_states, inv, switches=sw)
        anoms = anom_by_app.get(app_id, [])
        worst_conf = max((a.confidence for a in anoms), key=lambda c: rank.get(c, 0), default=None)
        apps_map.append(
            {
                "app": app_id,
                "name": app.name,
                "status": health.status,
                "anomaly_count": len(anoms),
                "worst_confidence": worst_conf,
                "open_problems": prob_by_app.get(app_id, 0),
                "shared": list(app.shared),
                "components": [
                    {
                        "id": f"{app_id}/{c.id}",
                        "name": c.name,
                        "kind": c.kind,
                        "status": comp_states[f"{app_id}/{c.id}"].status if f"{app_id}/{c.id}" in comp_states else "no_data",
                    }
                    for c in app.components
                ],
            }
        )

    shared_out = [
        {"id": sid, "name": sh.name, "kind": sh.kind}
        for sid, sh in sorted(inv.shared.items())
    ]
    return {"apps": apps_map, "shared": shared_out}


@entity_router.get("/{kind}/{entity_id:path}")
def get_entity_summary(
    kind: str,
    entity_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    """Header & applicable tabs for unified EntityPage (app, host, database, avi, nas, component)."""
    store: InventoryStore = request.app.state.inventory_store
    inv = store.current
    tabs_by_kind = {
        "app": ["overview", "anomalies", "logs", "traces", "jvm", "changes", "incidents", "versions", "actions", "dependencies"],
        "host": ["overview", "anomalies", "logs", "processes", "changes", "versions", "actions", "dependencies"],
        "database": ["overview", "anomalies", "top_queries", "changes", "dependencies"],
        "avi": ["overview", "anomalies", "dependencies"],
        "nas": ["overview", "anomalies", "dependencies"],
        "component": ["overview", "anomalies", "logs", "changes", "actions", "dependencies"],
    }
    if kind not in tabs_by_kind:
        raise HTTPException(status_code=404, detail=f"Unknown entity kind '{kind}'")

    title = entity_id
    if kind == "app" and entity_id in inv.apps:
        title = inv.apps[entity_id].name
    elif kind in ("database", "component") and entity_id in inv.components:
        title = inv.components[entity_id].name
    return {"kind": kind, "id": entity_id, "title": title, "tabs": tabs_by_kind[kind]}
