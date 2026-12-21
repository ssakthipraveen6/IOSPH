"""What changed for one app in a time window: one list from every change source SENTINEL has.

Sources: ServiceNow changes (app, component and host CIs), maintenance windows, host file
changes, fix actions that ran, and links discovered for the first time. Newest first.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from sentinel.actions.runner import ActionRunRow
from sentinel.changes_store import HostChangeRow
from sentinel.inventory.links import DiscoveredLinkRow
from sentinel.itsm.models import changes_between
from sentinel.maintenance import MaintenanceWindowRow

SOURCES = ("servicenow", "maintenance", "host_file", "fix_action", "new_link")


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat().replace("+00:00", "Z") if dt else None


def _app_parts(app: Any, app_id: str) -> tuple[dict[str, str], set[str]]:
    """``(ci -> component id, hosts)`` for an app (the app's own CI maps to the app id)."""
    ci_map: dict[str, str] = {}
    hosts: set[str] = set()
    if getattr(app, "snow_ci", None):
        ci_map[app.snow_ci] = app_id
    for c in app.components:
        cid = f"{app_id}/{c.id}"
        if c.snow_ci:
            ci_map[c.snow_ci] = cid
        hosts.update(h.lower() for h in c.hosts)
    for g in getattr(app, "node_groups", []):
        if getattr(g, "snow_ci", None):
            ci_map[g.snow_ci] = f"{app_id}/{g.id}"
        hosts.update(h.lower() for h in g.hosts)
    return ci_map, hosts


def what_changed(
    session: Session,
    inv: Any,
    app_id: str,
    since: datetime,
    until: datetime,
    *,
    component: str | None = None,
    host: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    app = inv.apps.get(app_id)
    if app is None:
        return []
    ci_map, hosts = _app_parts(app, app_id)
    host_l = host.lower() if host else None
    items: list[dict[str, Any]] = []

    def keep(comp: str | None, h: str | None) -> bool:
        if component and comp != component:
            return False
        if host_l and (h or "").lower() != host_l:
            return False
        return True

    for chg in session.scalars(changes_between(since, until)).all():
        target = ci_map.get(chg.ci)
        on_host = chg.ci.lower() if chg.ci.lower() in hosts else None
        if target is None and on_host is None:
            continue
        comp = target if target and "/" in target else None
        if not keep(comp, on_host):
            continue
        at = chg.actual_start or chg.planned_start or chg.closed_at
        items.append({
            "source": "servicenow", "at": _iso(at), "component": comp, "host": on_host,
            "title": f"{chg.number}: {chg.short_description}", "detail": chg.state, "ref": chg.number,
        })

    mw_rows = session.scalars(
        select(MaintenanceWindowRow).where(
            MaintenanceWindowRow.start <= until,
            or_(MaintenanceWindowRow.end.is_(None), MaintenanceWindowRow.end >= since),
        )
    ).all()
    for mw in mw_rows:
        sc = mw.scope or {}
        mw_app, mw_comp = sc.get("app"), sc.get("component")
        if mw_app != app_id and not (mw_comp and str(mw_comp).startswith(f"{app_id}/")):
            continue
        if not keep(mw_comp, None) and not (component and not mw_comp):
            continue
        items.append({
            "source": "maintenance", "at": _iso(mw.start), "component": mw_comp, "host": None,
            "title": f"Maintenance: {mw.reason}", "detail": f"until {_iso(mw.end) or 'open-ended'}", "ref": mw.id,
        })

    hc_rows = session.scalars(
        select(HostChangeRow).where(HostChangeRow.app == app_id, HostChangeRow.at >= since, HostChangeRow.at <= until)
    ).all()
    for hc in hc_rows:
        if not keep(hc.component, hc.host):
            continue
        items.append({
            "source": "host_file", "at": _iso(hc.at), "component": hc.component, "host": hc.host,
            "title": f"{hc.host}: {hc.path}", "detail": hc.change, "ref": hc.id,
        })

    runs = session.scalars(
        select(ActionRunRow).where(
            ActionRunRow.component_id.like(f"{app_id}/%"), ActionRunRow.started_at >= since, ActionRunRow.started_at <= until,
        )
    ).all()
    for run in runs:
        if not keep(run.component_id, None):
            continue
        items.append({
            "source": "fix_action", "at": _iso(run.started_at), "component": run.component_id, "host": None,
            "title": f"Fix action {run.action_id} ({run.state})", "detail": f"run by {run.run_by}", "ref": run.request_id,
        })

    own_ids = {f"app:{app_id}", *(f"{app_id}/{c.id}" for c in app.components), *(f"host:{h}" for h in hosts)}
    new_links = session.scalars(
        select(DiscoveredLinkRow).where(DiscoveredLinkRow.first_seen >= since, DiscoveredLinkRow.first_seen <= until)
    ).all()
    for ln in new_links:
        if ln.src not in own_ids and ln.dst not in own_ids:
            continue
        h = ln.src.removeprefix("host:") if ln.src.startswith("host:") else (ln.dst.removeprefix("host:") if ln.dst.startswith("host:") else None)
        comp = ln.src if ln.src.startswith(f"{app_id}/") else (ln.dst if ln.dst.startswith(f"{app_id}/") else None)
        if not keep(comp, h):
            continue
        items.append({
            "source": "new_link", "at": _iso(ln.first_seen), "component": comp, "host": h,
            "title": f"New {ln.kind} link: {ln.src} -> {ln.dst}", "detail": f"found by {ln.source}", "ref": ln.id,
        })

    items.sort(key=lambda i: i["at"] or "", reverse=True)
    return items[:limit]
