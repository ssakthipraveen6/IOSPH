from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from sentinel.audit import record
from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.inventory.loader import InventoryStore

router = APIRouter(prefix="/api/inventory", tags=["inventory"])


@router.get("")
def get_inventory(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    errors = request.app.state.inventory_errors
    apps = [
        {
            "app": app.app,
            "name": app.name,
            "owner_group": app.owner_group,
            "components": len(app.components),
        }
        for app in store.current.apps.values()
    ]
    return {
        "apps": apps,
        "errors": [{"file": e.file, "message": e.message} for e in errors],
    }


@router.post("/reload")
def reload_inventory(
    request: Request,
    user: SessionUser = Depends(require_role(Role.admin)),
    session: Session = Depends(get_session),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    result = store.reload()
    request.app.state.inventory_errors = result.errors
    record(
        session,
        user.username,
        "inventory.reload",
        "inventory",
        {"apps": len(result.inventory.apps), "errors": len(result.errors)},
    )
    return {
        "apps": len(result.inventory.apps),
        "components": len(result.inventory.components),
        "errors": [{"file": e.file, "message": e.message} for e in result.errors],
    }


def _map_for(request: Request, session: Session):
    from datetime import datetime, timezone

    from sentinel.inventory.depmap import build_dependency_map
    from sentinel.inventory.links import load_links

    inv = request.app.state.inventory_store.current
    now = datetime.now(timezone.utc)
    links = load_links(session, now)
    return inv, build_dependency_map(inv, links, now=now, max_age_days=inv.correlation.link_max_age_days), now


@router.get("/map")
@cached_view(60.0)
def get_dependency_map(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    """The dependency map: apps, components, servers, Avi VIPs, NAS exports and the links between them."""
    _inv, dep_map, now = _map_for(request, session)
    body = dep_map.to_dict()
    body["auto_shared"] = [
        {"node": nid, "label": dep_map.nodes[nid].label, "kind": dep_map.nodes[nid].kind, "apps": apps}
        for nid, apps in sorted(dep_map.auto_shared().items())
    ]
    body["generated_at"] = now.isoformat()
    return body


@router.get("/drift")
def get_drift(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    """Where discovery and agents disagree with the YAML and hosts files."""
    from sqlalchemy import select

    from sentinel.fleet import AgentRow
    from sentinel.inventory.drift import compute_drift, drift_to_dict

    inv, dep_map, now = _map_for(request, session)
    agents = session.scalars(select(AgentRow)).all()
    findings = compute_drift(inv, dep_map, agents)
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.kind] = counts.get(f.kind, 0) + 1
    avi_seen = [ln.last_seen for ln in dep_map.links if ln.source == "avi" and ln.last_seen]
    return {
        "generated_at": now.isoformat(),
        "findings": drift_to_dict(findings),
        "counts": counts,
        "warnings": sum(1 for f in findings if f.severity == "warning"),
        "discovery": {
            "avi_links": len(avi_seen),
            "avi_last_seen": max(avi_seen).isoformat() if avi_seen else None,
            "stale_links": len(dep_map.stale),
        },
    }
