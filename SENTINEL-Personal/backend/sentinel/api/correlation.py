"""Correlation view: how one problem runs from apps through components down to servers, VIPs, NAS and shared items.

``GET /api/correlation/{problem_id}`` returns, for one problem:

- ``chain``: the part of the dependency map around the problem, in four layers
  (apps, components, infrastructure, shared), each node marked root / affected / suspect /
  at_risk / context, and the links between them with where each link came from;
- ``candidates``: every root-cause candidate the engine scored, with its reasons;
- ``timeline``: the problem's alerts, ServiceNow changes and host file changes in time order;
- ``blast_radius``: apps that share a server, VIP or NAS export with the root but have no alert yet.

The problem list itself comes from ``GET /api/problems``.
"""
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from sentinel.api.cache import cached_view
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.correlate.engine import ProblemRow
from sentinel.db import get_session
from sentinel.envscope import request_scope
from sentinel.inventory.depmap import DependencyMap, build_dependency_map
from sentinel.inventory.loader import Inventory

router = APIRouter(prefix="/api/correlation", tags=["correlation"])

# Layer (column) of each map node kind in the view.
LAYER_OF_KIND = {"app": 0, "component": 1, "group": 1, "host": 2, "avi": 2, "nas": 2, "shared": 3}
LAYER_NAMES = ["Apps", "Components", "Infrastructure", "Shared services"]
# At most this many servers of one node group are drawn; the rest are counted.
MAX_HOSTS_PER_ITEM = 6
# How far after the problem start changes and host changes are still shown.
AFTER_START = timedelta(hours=1)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def _node_for(dep_map: DependencyMap, item: str) -> str | None:
    return dep_map.node_for(item) or (item if item in dep_map.nodes else None)


def _chain(problem: ProblemRow, dep_map: DependencyMap) -> dict[str, Any]:
    """The subgraph of the dependency map that explains this problem."""
    roles: dict[str, str] = {}
    affected = {n for n in (_node_for(dep_map, c) for c in problem.affected_components or []) if n}
    root = _node_for(dep_map, problem.root)
    suspects = {
        n
        for n in (_node_for(dep_map, c.get("component_id", "")) for c in problem.candidates or [])
        if n and n not in affected
    }
    at_risk = {f"app:{a.split(':', 1)[-1]}" for a in problem.at_risk_apps or []} & set(dep_map.nodes)
    affected_apps = {f"app:{a.split(':', 1)[-1]}" for a in problem.affected_apps or []} & set(dep_map.nodes)

    keep: set[str] = set()
    for n in affected | affected_apps | suspects | ({root} if root else set()):
        keep.add(n)
        keep |= dep_map.needs(n)
    # Path from each at-risk app down to the root (or suspect) it depends on.
    targets = ({root} if root else set()) | suspects
    for app in at_risk:
        keep.add(app)
        needs = dep_map.needs(app)
        for t in targets:
            if t in needs:
                keep |= {x for x in needs if t in dep_map.needs(x) or x == t}

    # Trim long server lists: keep the hosts that matter, count the rest.
    important = affected | suspects | ({root} if root else set())
    direct_users: dict[str, set[str]] = {}
    for ln in dep_map.links:
        if ln.dst.startswith("host:"):
            direct_users.setdefault(ln.dst, set()).add(ln.src)
    hidden: dict[str, int] = {}
    shown_hosts: set[str] = set()
    dropped: set[str] = set()
    for n in sorted(keep):
        node = dep_map.nodes.get(n)
        if node is None or node.kind not in ("component", "group"):
            continue
        hosts = sorted(x for x in dep_map.direct_needs(n) if x.startswith("host:"))
        if len(hosts) <= MAX_HOSTS_PER_ITEM:
            shown_hosts.update(hosts)
            continue
        # A host stays when it is itself the root or a suspect, or another affected item runs on it.
        must = {h for h in hosts if h in important or (direct_users.get(h, set()) & important) - {n}}
        shown = sorted(must) + [h for h in hosts if h not in must][: max(0, MAX_HOSTS_PER_ITEM - len(must))]
        shown_hosts.update(shown)
        dropped.update(h for h in hosts if h not in shown)
        hidden[n] = len(hosts) - len(shown)
    keep -= dropped - shown_hosts

    for n in keep:
        roles[n] = "context"
    for n in at_risk:
        roles[n] = "at_risk"
    for n in affected_apps | affected:
        roles[n] = "affected"
    for n in suspects:
        if roles.get(n) == "context":
            roles[n] = "suspect"
    if root:
        roles[root] = "root"

    nodes = []
    for n in sorted(keep):
        node = dep_map.nodes.get(n)
        if node is None:
            continue
        nodes.append({
            "id": n,
            "kind": node.kind,
            "label": node.label,
            "app": node.app,
            "layer": LAYER_OF_KIND.get(node.kind, 2),
            "role": roles.get(n, "context"),
            "declared": node.declared,
            "hidden_hosts": hidden.get(n, 0),
        })
    links = []
    for ln in dep_map.links:
        if ln.src in keep and ln.dst in keep:
            links.append({
                "from": ln.src, "to": ln.dst, "kind": ln.kind, "source": ln.source,
                "last_seen": _iso(ln.last_seen),
            })
    return {"layers": LAYER_NAMES, "nodes": nodes, "links": links}


def _candidates(problem: ProblemRow, dep_map: DependencyMap) -> list[dict[str, Any]]:
    out = []
    for i, c in enumerate(problem.candidates or []):
        cid = c.get("component_id", "")
        n = _node_for(dep_map, cid)
        node = dep_map.nodes.get(n) if n else None
        out.append({
            "rank": i + 1,
            "id": cid,
            "label": node.label if node else cid,
            "kind": node.kind if node else None,
            "score": c.get("score", 0.0),
            "reasons": list(c.get("reasons") or []),
            "is_root": cid == problem.root,
        })
    return out


def _cis(problem: ProblemRow, inv: Inventory) -> set[str]:
    cis: set[str] = set()
    for cid in [*(problem.affected_components or []), problem.root]:
        comp = inv.components.get(cid)
        if comp is not None and comp.snow_ci:
            cis.add(comp.snow_ci)
        app = inv.apps.get(cid.split("/", 1)[0])
        if app is not None and app.snow_ci:
            cis.add(app.snow_ci)
    if problem.root.startswith("shared/"):
        item = inv.shared.get(problem.root.split("/", 1)[1])
        if item is not None:
            cis.add(item.snow_ci)
    return cis


def _timeline(problem: ProblemRow, inv: Inventory, session: Session) -> list[dict[str, Any]]:
    from sentinel.alerts.engine import AlertRow
    from sentinel.changes_store import HostChangeRow
    from sentinel.itsm.models import ChangeRow

    cfg = inv.correlation
    start = problem.started_at if problem.started_at.tzinfo else problem.started_at.replace(tzinfo=timezone.utc)
    events: list[dict[str, Any]] = []

    alert_ids = list(problem.alerts or [])
    if alert_ids:
        for a in session.scalars(select(AlertRow).where(AlertRow.id.in_(alert_ids))).all():
            events.append({
                "at": _iso(a.started_at), "kind": "alert", "item": a.component_id,
                "title": a.rule_id, "detail": f"{a.severity}" + (f", value {a.last_value:g}" if a.last_value is not None else ""),
                "ended_at": _iso(a.ended_at),
            })

    cis = _cis(problem, inv)
    since = start - timedelta(minutes=cfg.change_lookback_minutes)
    until = start + AFTER_START
    if cis:
        for c in session.scalars(select(ChangeRow).where(ChangeRow.ci.in_(sorted(cis)))).all():
            at = c.closed_at or c.actual_end or c.actual_start or c.planned_start
            if at is None:
                continue
            at_utc = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
            if since <= at_utc <= until:
                events.append({
                    "at": _iso(at), "kind": "change", "item": c.ci, "title": c.number,
                    "detail": f"{c.short_description} ({c.state})",
                    "likely_trigger": c.number == problem.likely_change,
                })

    apps = {a.split(":", 1)[-1] for a in problem.affected_apps or []}
    h_since = start - timedelta(minutes=cfg.host_change_lookback_minutes)
    if apps:
        for h in session.scalars(
            select(HostChangeRow).where(HostChangeRow.app.in_(sorted(apps)), HostChangeRow.at >= h_since, HostChangeRow.at <= until)
        ).all():
            events.append({
                "at": _iso(h.at), "kind": "host_change", "item": h.host, "title": h.path,
                "detail": f"{h.change} on {h.host} ({h.component})",
            })

    events.sort(key=lambda e: e["at"] or "")
    return events


def _blast_radius(problem: ProblemRow, dep_map: DependencyMap, inv: Inventory) -> list[dict[str, Any]]:
    """Apps without an alert that share the root's servers, VIPs or NAS exports, or depend on the root."""
    root = _node_for(dep_map, problem.root)
    if root is None:
        return []
    affected = {a.split(":", 1)[-1] for a in problem.affected_apps or []}
    kinds = set(inv.correlation.group_on_common)
    via: dict[str, set[str]] = {}
    shared_nodes = [root] if dep_map.nodes[root].kind in kinds | {"shared"} else []
    shared_nodes += [n for n in dep_map.direct_needs(root) if dep_map.nodes.get(n) and dep_map.nodes[n].kind in kinds]
    for n in shared_nodes:
        for app in dep_map.apps_using(n):
            if app not in affected:
                via.setdefault(app, set()).add(dep_map.nodes[n].label)
    for app in dep_map.apps_using(root):
        if app not in affected:
            via.setdefault(app, set()).add(dep_map.nodes[root].label)
    return [
        {"app": app, "name": inv.apps[app].name if app in inv.apps else app, "via": sorted(v)}
        for app, v in sorted(via.items())
    ]


@router.get("/tuning")
@cached_view(60.0)
def get_tuning(
    request: Request,
    days: int = Query(default=90, ge=7, le=365),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    """How often each kind of evidence pointed at the real root, and suggested weights."""
    from sentinel.correlate.tuning import tuning_report, verdict_rows
    from sentinel.envscope import current_env

    inv: Inventory = request.app.state.inventory_store.current
    now = datetime.now(timezone.utc)
    rows = verdict_rows(session, now, days, demo=current_env.get() == "stg_demo")
    return {"days": days, **tuning_report(rows, inv.correlation)}


@router.get("/{problem_id}")
def get_correlation(
    problem_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    from sentinel.inventory.links import load_links

    row = session.get(ProblemRow, problem_id)
    if row is None or not request_scope(request).has_problem(row.root, row.affected_components):
        raise HTTPException(status_code=404, detail="Problem not found")
    inv: Inventory = request.app.state.inventory_store.current
    now = datetime.now(timezone.utc)
    dep_map = build_dependency_map(inv, load_links(session, now), now=now, max_age_days=inv.correlation.link_max_age_days)
    return {
        "problem": {
            "id": row.id,
            "status": row.status,
            "root": row.root,
            "layer": row.layer,
            "confidence": row.confidence,
            "started_at": _iso(row.started_at),
            "likely_change": row.likely_change,
            "affected_apps": row.affected_apps or [],
            "at_risk_apps": row.at_risk_apps or [],
            "affected_components": row.affected_components or [],
            "folded_alerts": row.folded_alerts,
            "verdict": row.verdict,
            "actual_root": row.actual_root,
        },
        "chain": _chain(row, dep_map),
        "candidates": _candidates(row, dep_map),
        "timeline": _timeline(row, inv, session),
        "blast_radius": _blast_radius(row, dep_map, inv),
    }
