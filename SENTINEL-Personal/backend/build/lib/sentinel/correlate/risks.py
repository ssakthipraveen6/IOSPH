"""What may break next: items that will hurt one or more apps soon, before any alert fires.

Four kinds, each with the apps behind it (from the dependency map):

- ``runway``: a disk, memory or CPU forecast reaches 100 % within 3 days;
- ``expiry``: a certificate or licence ends within 14 days;
- ``change``: a ServiceNow change starts in the next 72 hours on a shared item, server,
  VIP, NAS export or component that other apps use;
- ``single_point``: an Avi virtual service with one pool member, or a server that three
  or more apps use.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable

from sentinel.inventory.depmap import DependencyMap, avi_node, host_node
from sentinel.inventory.loader import Inventory
from sentinel.timeutil import iso_utc as _iso

RUNWAY_DAYS = 3
WATCH_DAYS = 14
EXPIRY_DAYS = 14
CHANGE_HOURS = 72
SPOF_MIN_APPS = 3

_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _configured_at_risk_days() -> int:
    try:
        from sentinel.config import Settings

        return int(Settings().at_risk_days)
    except Exception:
        return 14


def _apps_for_host(dep_map: DependencyMap, host: str) -> list[str]:
    node = host_node(host)
    return sorted(dep_map.apps_using(node, through_apps=False)) if node in dep_map.nodes else []


def runway_risks(
    items: Iterable[dict],
    dep_map: DependencyMap,
    now: datetime,
    *,
    at_risk_days: int | None = None,
) -> list[dict]:
    out = []
    window_days = at_risk_days if at_risk_days is not None else _configured_at_risk_days()
    limit = now + timedelta(days=window_days)
    for it in items:
        at = it.get("hits_limit_at")
        if not at:
            continue
        when = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        if when > limit:
            continue
        what = {"disk_used_pct": "Disk", "mem_used_pct": "Memory", "cpu_used_pct": "CPU"}.get(it["metric"], it["metric"])
        where = f"{it['host']} {it['mount']}".strip()
        hours = max(0, int((when - now).total_seconds() // 3600))
        days = hours / 24.0
        level = "act" if days < RUNWAY_DAYS else "watch"
        out.append({
            "kind": "runway",
            "level": level,
            "severity": "high" if hours < 24 else ("medium" if level == "act" else "low"),
            "item": where,
            "title": f"{what} on {where} full in about {hours} h" if days < 3 else f"{what} on {where} full in {days:.0f} d",
            "detail": f"now {it['current_pct']} %, growing {it['slope_pct_per_day']} % a day",
            "due_at": _iso(when),
            "apps": _apps_for_host(dep_map, it["host"]),
        })
    return out


def expiry_risks(
    licences: Iterable[dict],
    certificates: Iterable[dict],
    dep_map: DependencyMap,
    credentials: Iterable[dict] = (),
    *,
    at_risk_days: int | None = None,
) -> list[dict]:
    out = []
    window_days = at_risk_days if at_risk_days is not None else _configured_at_risk_days()
    for lic in licences:
        days = lic.get("days_left")
        if days is None or days > window_days:
            continue
        out.append({
            "kind": "expiry",
            "severity": "high" if days <= 3 else "medium",
            "item": f"{lic['app']} {lic['product']}",
            "title": f"{lic['product']} licence of {lic['app']} ends in {int(days)} days",
            "detail": "licence",
            "due_at": None,
            "apps": [lic["app"]] if lic.get("app") else [],
        })
    for cert in certificates:
        days = cert.get("days_left")
        if days is None or days > window_days:
            continue
        apps = set(cert.get("apps") or []) | ({cert["app"]} if cert.get("app") else set())
        if cert.get("host"):
            apps |= set(_apps_for_host(dep_map, cert["host"]))
        where = cert.get("host") or (cert.get("locations") or [""])[0] or cert.get("subject") or "unknown location"
        out.append({
            "kind": "expiry",
            "severity": "high" if days <= 3 else "medium",
            "item": where,
            "title": f"Certificate on {where} ends in {int(days)} days",
            "detail": "certificate",
            "due_at": None,
            "apps": sorted(apps),
        })
    for cred in credentials:
        # Certificates are already on the certificates list; keys and passwords only show here.
        if cred.get("kind") == "certificate":
            continue
        days = cred.get("days_left")
        if days is None or days > window_days:
            continue
        apps = {cred["app"]} if cred.get("app") else set()
        apps |= set(cred.get("used_by") or [])
        out.append({
            "kind": "expiry",
            "severity": "high" if days <= 3 else "medium",
            "item": f"{cred.get('app')} {cred.get('credential')}",
            "title": f"{cred.get('kind') or 'Credential'} {cred.get('credential')} of {cred.get('app')} ends in {int(days)} days",
            "detail": "credential",
            "due_at": None,
            "apps": sorted(apps),
        })
    return out


def ci_nodes(inv: Inventory, dep_map: DependencyMap) -> dict[str, str]:
    """ServiceNow CI (lower case) → map node, for components, shared items, servers and VIPs."""
    out: dict[str, str] = {}
    for app_id, app in inv.apps.items():
        if app.snow_ci and f"app:{app_id}" in dep_map.nodes:
            out[app.snow_ci.lower()] = f"app:{app_id}"
    for cid, comp in inv.components.items():
        node = dep_map.node_for(cid)
        if comp.snow_ci and node:
            out[comp.snow_ci.lower()] = node
    for sid, item in inv.shared.items():
        if getattr(item, "snow_ci", None) and f"shared/{sid}" in dep_map.nodes:
            out[item.snow_ci.lower()] = f"shared/{sid}"
    for nid, node in dep_map.nodes.items():
        if node.kind in ("host", "avi"):
            out.setdefault(node.label.lower(), nid)
    return out


def change_risks(changes: Iterable[Any], inv: Inventory, dep_map: DependencyMap, now: datetime) -> list[dict]:
    """ServiceNow changes starting soon on an item that apps depend on."""
    index = ci_nodes(inv, dep_map)
    out = []
    until = now + timedelta(hours=CHANGE_HOURS)
    for chg in changes:
        start = chg.planned_start
        if start is None or not (now <= start <= until) or chg.closed_at is not None:
            continue
        node = index.get((chg.ci or "").lower())
        if node is None:
            continue
        apps = sorted(dep_map.apps_using(node))
        if not apps:
            continue
        hours = int((start - now).total_seconds() // 3600)
        out.append({
            "kind": "change",
            "severity": "medium" if len(apps) > 1 else "low",
            "item": node,
            "title": f"Change {chg.number} on {chg.ci} starts in {hours} h",
            "detail": chg.short_description,
            "due_at": _iso(start),
            "apps": apps,
            "change": chg.number,
        })
    return out


def single_point_risks(dep_map: DependencyMap) -> list[dict]:
    out = []
    for nid, node in dep_map.nodes.items():
        if node.kind == "avi":
            members = [d for d in dep_map.direct_needs(nid) if d.startswith("host:")]
            apps = sorted(dep_map.apps_using(nid, through_apps=False))
            if len(members) == 1 and apps:
                out.append({
                    "kind": "single_point",
                    "severity": "medium",
                    "item": nid,
                    "title": f"VIP {node.label} has one pool member ({members[0][5:]})",
                    "detail": "one server failure takes the VIP down",
                    "due_at": None,
                    "apps": apps,
                })
        elif node.kind == "host":
            apps = sorted(dep_map.apps_using(nid, through_apps=False))
            if len(apps) >= SPOF_MIN_APPS:
                out.append({
                    "kind": "single_point",
                    "severity": "low",
                    "item": nid,
                    "title": f"Server {node.label} carries {len(apps)} apps",
                    "detail": "one server failure hits every app on it",
                    "due_at": None,
                    "apps": apps,
                })
    return out


def order_risks(items: list[dict]) -> list[dict]:
    far = "9999"
    return sorted(items, key=lambda r: (_SEVERITY_ORDER.get(r["severity"], 3), r.get("due_at") or far, -len(r["apps"]), r["title"]))
