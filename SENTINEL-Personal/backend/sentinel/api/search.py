"""Find asset: one search box in the header for apps, components, servers, IPs, VIPs and tickets.

Matches are case-insensitive substrings against the inventory of the current PROD/STG view,
plus problem ids and ServiceNow change numbers. Each result carries the page to open.
"""
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.correlate.engine import ProblemRow
from sentinel.db import get_session
from sentinel.envscope import request_scope
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import ChangeRow

router = APIRouter(prefix="/api/search", tags=["search"])

# Lower rank shows first: exact matches, then prefix matches, then the rest.
_KIND_ORDER = {"app": 0, "host": 1, "component": 2, "node_group": 3, "shared": 4, "problem": 5, "change": 6}


def _rank(q: str, *values: str | None) -> int | None:
    """0 = exact, 1 = starts with, 2 = contains, None = no match."""
    best: int | None = None
    for v in values:
        if not v:
            continue
        lv = v.lower()
        r = 0 if lv == q else 1 if lv.startswith(q) else 2 if q in lv else None
        if r is not None and (best is None or r < best):
            best = r
    return best


def search_inventory(inv, q: str) -> list[dict]:
    """Inventory matches for ``q`` (already lower-case and stripped)."""
    out: list[dict] = []
    host_owners: dict[str, list[str]] = {}

    for app_id, app in inv.apps.items():
        r = _rank(q, app_id, app.name, app.snow_ci)
        if r is not None:
            out.append({"kind": "app", "id": app_id, "label": app.name, "detail": f"Application · {app_id}",
                        "link": f"/apps/{app_id}", "rank": r})
        for comp in app.components:
            for h in comp.hosts:
                host_owners.setdefault(h, []).append(f"{app.name} / {comp.name}")
            r = _rank(q, comp.id, comp.name, comp.snow_ci, *comp.hosts)
            if r is not None:
                where = ", ".join(comp.hosts[:3]) + (" …" if len(comp.hosts) > 3 else "")
                kind_label = comp.kind.replace("_", " ")
                out.append({"kind": "component", "id": f"{app_id}/{comp.id}", "label": comp.name,
                            "detail": f"{app.name} · {kind_label}" + (f" · {where}" if where else ""),
                            "link": f"/apps/{app_id}/{comp.id}", "rank": r})
        for grp in app.node_groups:
            for h in grp.hosts:
                host_owners.setdefault(h, []).append(f"{app.name} / {grp.name}")
            r = _rank(q, grp.id, grp.name, grp.snow_ci)
            if r is not None:
                out.append({"kind": "node_group", "id": f"{app_id}/{grp.id}", "label": grp.name,
                            "detail": f"{app.name} · node group · {len(grp.hosts)} host(s)",
                            "link": f"/apps/{app_id}", "rank": r})

    for host, owners in host_owners.items():
        ip = inv.host_ip.get(host)
        r = _rank(q, host, ip)
        if r is None:
            continue
        # Only real servers get a host page; URLs and VIP names are covered by their component.
        if "://" in host:
            continue
        bits = [b for b in (ip, inv.host_os.get(host)) if b]
        detail = " · ".join([*bits, owners[0] + (f" (+{len(owners) - 1})" if len(owners) > 1 else "")])
        out.append({"kind": "host", "id": host, "label": host, "detail": detail,
                    "link": f"/hosts/{host}", "rank": r})

    for sid, item in inv.shared.items():
        r = _rank(q, sid, item.name, item.snow_ci)
        if r is not None:
            out.append({"kind": "shared", "id": sid, "label": item.name,
                        "detail": f"Shared · {str(item.kind).replace('_', ' ')}", "link": "/inventory", "rank": r})
    return out


@router.get("")
def find_asset(
    request: Request,
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(default=20, ge=1, le=50),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    needle = q.strip().lower()
    if len(needle) < 2:
        return {"query": q, "results": []}
    store: InventoryStore = request.app.state.inventory_store
    results = search_inventory(store.current, needle)
    scope = request_scope(request)
    like = f"%{needle}%"

    for p in session.execute(
        select(ProblemRow).where(ProblemRow.id.ilike(like)).order_by(ProblemRow.started_at.desc()).limit(limit)
    ).scalars():
        if not scope.has_problem(p.root, p.affected_components):
            continue
        results.append({"kind": "problem", "id": p.id, "label": p.id, "detail": f"Problem · {p.status} · {p.root}",
                        "link": "/problems", "rank": _rank(needle, p.id) or 0})

    for c in session.execute(
        select(ChangeRow).where(or_(ChangeRow.number.ilike(like), ChangeRow.ci.ilike(like)))
        .order_by(ChangeRow.planned_start.desc()).limit(limit)
    ).scalars():
        if not scope.has_ci(c.ci):
            continue
        r = _rank(needle, c.number, c.ci)
        results.append({"kind": "change", "id": c.number, "label": c.number,
                        "detail": f"Change · {c.state} · {c.short_description[:60]}",
                        "link": "/changes", "rank": 2 if r is None else r})

    results.sort(key=lambda x: (x["rank"], _KIND_ORDER[x["kind"]], x["label"].lower()))
    for x in results:
        x.pop("rank", None)
    return {"query": q, "results": results[:limit]}
