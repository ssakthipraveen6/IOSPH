"""Per-application subgraph and estate-wide dependency graph builders."""
from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any

from sentinel.inventory.depmap import DependencyMap, Link
from sentinel.inventory.loader import Inventory

MAX_HOSTS_PER_GROUP = 6

_LAYERS_ORDER = ("edge", "component", "hosts", "data", "shared")


def _node_layer(node_id: str, kind: str, inv: Inventory) -> str:
    if kind == "avi":
        return "edge"
    if kind == "component":
        comp = inv.components.get(node_id)
        if comp is not None:
            if comp.kind in ("url", "avi_vs"):
                return "edge"
            if comp.kind == "database":
                return "data"
            if comp.kind == "nas_share":
                return "data"
        return "component"
    if kind in ("group", "host", "k8s", "ip"):
        return "hosts"
    if kind == "nas":
        return "data"
    if kind in ("shared", "app"):
        return "shared"
    return "component"


def _is_stale(link: Link, now: datetime, max_age_days: int) -> bool:
    if link.last_seen is None:
        return False
    seen = link.last_seen if link.last_seen.tzinfo else link.last_seen.replace(tzinfo=timezone.utc)
    ref = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    return (ref - seen) > timedelta(days=max_age_days)


def build_app_map(
    inv: Inventory,
    dep_map: DependencyMap,
    app_id: str,
    states: dict[str, Any],
    now: datetime,
    *,
    expand: str | None = None,
    overlays: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a layered, host-capped subgraph for `app_id` plus 1-hop shared/app neighbours."""
    root_id = f"app:{app_id}"
    if root_id not in dep_map.nodes:
        return {"app": app_id, "nodes": [], "links": [], "layers": list(_LAYERS_ORDER)}

    fwd: dict[str, list[Link]] = defaultdict(list)
    rev: dict[str, list[Link]] = defaultdict(list)
    for lk in dep_map.links:
        fwd[lk.src].append(lk)
        rev[lk.dst].append(lk)

    # 1. Forward walk from app:<app_id>
    visited: set[str] = {root_id}
    queue: deque[str] = deque([root_id])
    while queue:
        cur = queue.popleft()
        for lk in fwd.get(cur, ()):
            if lk.dst not in visited:
                visited.add(lk.dst)
                # Do not walk past shared items or other apps into their private internals
                dst_node = dep_map.nodes.get(lk.dst)
                if dst_node and dst_node.kind not in ("shared", "app"):
                    queue.append(lk.dst)

    # 2. Compute other apps per reached shared item (B7: do NOT pull all apps in by default)
    shared_other_apps: dict[str, list[str]] = {}
    extra_apps: set[str] = set()
    for nid in list(visited):
        node = dep_map.nodes.get(nid)
        if node and node.kind == "shared":
            others_for_sh: set[str] = set()
            for lk in rev.get(nid, ()):
                src_node = dep_map.nodes.get(lk.src)
                if src_node and src_node.app and src_node.app != app_id:
                    others_for_sh.add(src_node.app)
            sid = nid.removeprefix("shared/")
            for aid, af in inv.apps.items():
                if aid != app_id and getattr(af, "enabled", True) and sid in (getattr(af, "shared", []) or []):
                    others_for_sh.add(aid)
            sorted_others = sorted(others_for_sh)
            shared_other_apps[nid] = sorted_others

            # Expand shared item if requested (?expand=shared/<id>), capped at 8
            if expand == nid:
                for other_aid in sorted_others[:8]:
                    if f"app:{other_aid}" in dep_map.nodes:
                        extra_apps.add(f"app:{other_aid}")

    # Add other apps that have an open problem involving a shared item we use
    overlay_map = overlays or {}
    for nid in list(visited):
        if nid.startswith("shared/"):
            ov = overlay_map.get(nid, {})
            prob = ov.get("problem")
            if prob and isinstance(prob, dict):
                for aff in prob.get("affected_apps") or []:
                    aff_id = str(aff).removeprefix("app:")
                    if aff_id != app_id and f"app:{aff_id}" in dep_map.nodes:
                        extra_apps.add(f"app:{aff_id}")

    # 3. depends_on_apps in either direction
    app_file = inv.apps.get(app_id)
    if app_file:
        for dep_app in getattr(app_file, "depends_on_apps", []) or []:
            if f"app:{dep_app}" in dep_map.nodes:
                extra_apps.add(f"app:{dep_app}")
    for other_id, other_app in inv.apps.items():
        if other_id != app_id and app_id in (getattr(other_app, "depends_on_apps", []) or []):
            if f"app:{other_id}" in dep_map.nodes:
                extra_apps.add(f"app:{other_id}")

    visited.update(extra_apps)

    # 4. Collapse groups over MAX_HOSTS_PER_GROUP unless expanded
    hidden_hosts: set[str] = set()
    host_to_group: dict[str, str] = {}
    group_counts: dict[str, dict[str, int]] = {}

    def _status_for(nid: str) -> str:
        ov = overlay_map.get(nid, {})
        if "status" in ov:
            return str(ov["status"])
        st = states.get(nid)
        if st is not None:
            return str(getattr(st, "status", "no_data"))
        return "no_data"

    for nid in list(visited):
        node = dep_map.nodes.get(nid)
        if not node or node.kind != "group":
            continue
        host_children = [
            lk.dst for lk in fwd.get(nid, ())
            if lk.dst in visited and dep_map.nodes.get(lk.dst) and dep_map.nodes[lk.dst].kind == "host"
        ]
        counts = {"count": len(host_children), "ok": 0, "warn": 0, "crit": 0, "no_data": 0}
        for hid in host_children:
            hst = _status_for(hid)
            if hst == "healthy":
                counts["ok"] += 1
            elif hst == "warning":
                counts["warn"] += 1
            elif hst == "critical":
                counts["crit"] += 1
            else:
                counts["no_data"] += 1
        group_counts[nid] = counts

        is_expanded = expand in (nid, nid.removeprefix("group:"))
        if len(host_children) > MAX_HOSTS_PER_GROUP and not is_expanded:
            hidden_hosts.update(host_children)
            for hid in host_children:
                host_to_group[hid] = nid

    kept_ids = visited - hidden_hosts
    max_age_days = int(getattr(getattr(inv, "correlation", None), "link_max_age_days", 14))

    nodes_out: list[dict[str, Any]] = []
    for nid in sorted(kept_ids):
        node = dep_map.nodes.get(nid)
        if not node:
            continue
        layer = "component" if nid == root_id else _node_layer(nid, node.kind, inv)
        ov = overlay_map.get(nid, {})
        item: dict[str, Any] = {
            "id": nid,
            "kind": node.kind,
            "label": node.label,
            "app": node.app,
            "layer": layer,
            "declared": node.declared,
            "status": _status_for(nid),
        }
        if ov.get("changed_24h") or any(
            bool(overlay_map.get(h_id, {}).get("changed_24h", False))
            for h_id, g_id in host_to_group.items()
            if g_id == nid
        ):
            item["changed_24h"] = True
        if ov.get("anomaly"):
            item["anomaly"] = True
        if ov.get("problem"):
            item["problem"] = ov["problem"]
        if ov.get("maintenance"):
            item["maintenance"] = True
        if nid in group_counts:
            item["counts"] = group_counts[nid]
            item["collapsed"] = group_counts[nid]["count"] > MAX_HOSTS_PER_GROUP and expand not in (nid, nid.removeprefix("group:"))
        if nid in shared_other_apps:
            others_list = shared_other_apps[nid]
            item["other_apps"] = len(others_list)
            item["other_app_ids"] = others_list[:8]
            if expand == nid and len(others_list) > 8:
                item["hidden_count"] = len(others_list) - 8
        nodes_out.append(item)

    links_out: list[dict[str, Any]] = []
    seen_edges: dict[tuple[str, str, str], dict[str, Any]] = {}
    for lk in dep_map.links:
        src = host_to_group.get(lk.src, lk.src)
        dst = host_to_group.get(lk.dst, lk.dst)
        if src == dst:
            continue
        if src in kept_ids and dst in kept_ids:
            remapped = (src != lk.src) or (dst != lk.dst)
            key = (src, dst, lk.kind)
            existing_lk = seen_edges.get(key)
            if existing_lk is not None:
                if remapped:
                    existing_lk["via_hosts"] = int(existing_lk.get("via_hosts", 0)) + 1
                continue
            entry: dict[str, Any] = {
                "src": src,
                "dst": dst,
                "kind": lk.kind,
                "source": lk.source,
                "confidence": lk.confidence,
            }
            if lk.last_seen:
                entry["last_seen"] = lk.last_seen.isoformat().replace("+00:00", "Z")
            if _is_stale(lk, now, max_age_days):
                entry["stale"] = True
            if remapped:
                entry["via_hosts"] = 1
            seen_edges[key] = entry
            links_out.append(entry)

    # Synthetic app->app links for depends_on_apps and shared usage
    for other_app_node in sorted(extra_apps):
        other_id = other_app_node.removeprefix("app:")
        if app_file and other_id in (getattr(app_file, "depends_on_apps", []) or []):
            key = (root_id, other_app_node, "depends_on_app")
            if key not in seen_edges:
                entry = {
                    "src": root_id,
                    "dst": other_app_node,
                    "kind": "depends_on_app",
                    "source": "yaml",
                    "confidence": 1.0,
                    "last_seen": None,
                    "stale": False,
                }
                seen_edges[key] = entry
                links_out.append(entry)
        other_file = inv.apps.get(other_id)
        if other_file and app_id in (getattr(other_file, "depends_on_apps", []) or []):
            key = (other_app_node, root_id, "depends_on_app")
            if key not in seen_edges:
                entry = {
                    "src": other_app_node,
                    "dst": root_id,
                    "kind": "depends_on_app",
                    "source": "yaml",
                    "confidence": 1.0,
                    "last_seen": None,
                    "stale": False,
                }
                seen_edges[key] = entry
                links_out.append(entry)

    return {
        "app": app_id,
        "layers": list(_LAYERS_ORDER),
        "nodes": nodes_out,
        "links": links_out,
    }


_REGIONS = ("emea", "apac", "amer")


def app_regions(app_file: Any) -> list[str]:
    """Regions an app runs in: its ``regions`` list plus the regions of its components and node groups.

    ``region`` on an app is a time zone (for example "Asia/Kolkata"), so it counts only when it
    is itself a region name (the demo files use ``region: emea``).
    """
    found: set[str] = {str(r) for r in (getattr(app_file, "regions", None) or [])}
    own = str(getattr(app_file, "region", "") or "").lower()
    if own in _REGIONS:
        found.add(own)
    for item in [*getattr(app_file, "components", []), *getattr(app_file, "node_groups", [])]:
        r = getattr(item, "region", None)
        if r:
            found.add(str(r))
    return sorted(r for r in found if r in _REGIONS)


def build_estate_graph(
    inv: Inventory,
    dep_map: DependencyMap,
    states: dict[str, Any],
    open_problems: list[Any],
) -> dict[str, Any]:
    """Build compact estate-wide graph of apps, shared items, and counted links (no hosts)."""
    worst_rank = {"critical": 3, "warning": 2, "no_data": 1, "healthy": 0}

    # Index open problems by app role and shared root
    problem_roots: dict[str, str] = {}
    app_problem_status: dict[str, str] = {}
    for p in open_problems:
        root_comp = getattr(p, "root", None) or ""
        pid = str(getattr(p, "id", ""))
        if root_comp:
            problem_roots[root_comp] = pid
            root_app = root_comp.split("/", 1)[0].removeprefix("app:") if ("/" in root_comp or root_comp.startswith("app:")) else None
            if root_app:
                app_problem_status[root_app] = "critical"
        for aff in (getattr(p, "affected_apps", None) or []):
            app_problem_status[str(aff).removeprefix("app:")] = "critical"
        for risk in (getattr(p, "at_risk_apps", None) or []):
            r_app = str(risk).removeprefix("app:")
            if app_problem_status.get(r_app) != "critical":
                app_problem_status[r_app] = "warning"

    def _app_status(aid: str) -> str:
        app_file = inv.apps.get(aid)
        if not app_file:
            return "no_data"
        best = "healthy"
        has_any = False
        for c in app_file.components:
            st = states.get(f"{aid}/{c.id}") or states.get(c.id)
            if st is None:
                continue
            has_any = True
            s_val = str(getattr(st, "status", "no_data"))
            if worst_rank.get(s_val, 0) > worst_rank.get(best, 0):
                best = s_val
        for ng in getattr(app_file, "node_groups", []):
            if not getattr(ng, "enabled", True):
                continue
            for h in ng.hosts:
                hst = states.get(f"host:{h.strip().lower()}")
                if hst is None:
                    continue
                has_any = True
                s_val = str(getattr(hst, "status", "no_data"))
                if worst_rank.get(s_val, 0) > worst_rank.get(best, 0):
                    best = s_val
        prob_st = app_problem_status.get(aid)
        if prob_st:
            if not has_any or worst_rank.get(prob_st, 0) > worst_rank.get(best, 0):
                best = prob_st
            has_any = True
        return best if has_any else "no_data"

    apps_out: list[dict[str, Any]] = []
    for aid in sorted(inv.apps):
        app_file = inv.apps[aid]
        if not getattr(app_file, "enabled", True):
            continue
        unique_hosts: set[str] = set()
        for c in app_file.components:
            if c.kind == "server":
                unique_hosts.update(c.hosts)
        for g in getattr(app_file, "node_groups", []):
            if getattr(g, "enabled", True):
                unique_hosts.update(g.hosts)
        apps_out.append(
            {
                "id": f"app:{aid}",
                "app": aid,
                "label": app_file.name or aid,
                "category": getattr(app_file, "category", None) or "Other",
                "region": getattr(app_file, "region", "UTC"),
                "regions": app_regions(app_file),
                "tier": getattr(app_file, "tier", 2),
                "status": _app_status(aid),
                "host_count": len(unique_hosts),
            }
        )

    shared_apps: dict[str, set[str]] = defaultdict(set)
    for lk in dep_map.links:
        dst_node = dep_map.nodes.get(lk.dst)
        src_node = dep_map.nodes.get(lk.src)
        if dst_node and dst_node.kind == "shared" and src_node and src_node.app:
            shared_apps[lk.dst].add(src_node.app)
    for aid, app_file in inv.apps.items():
        if not getattr(app_file, "enabled", True):
            continue
        for sid in getattr(app_file, "shared", []) or []:
            shared_apps[f"shared/{sid}"].add(aid)

    shared_out: list[dict[str, Any]] = []
    for sid in sorted(inv.shared):
        sh = inv.shared[sid]
        nid = f"shared/{sid}"
        sh_st = states.get(nid)
        sh_source = str(getattr(sh_st, "source", "check")) if sh_st is not None else "none"
        sh_reason = str(getattr(sh_st, "reason", "")) if sh_st is not None else "no status for this item"
        if nid in problem_roots:
            sh_status = "critical"
            sh_source, sh_reason = "problem", f"root of open problem {problem_roots[nid]}"
        elif sh_st is not None:
            sh_status = str(getattr(sh_st, "status", "no_data"))
        else:
            sh_status = "no_data"
        shared_out.append(
            {
                "id": nid,
                "label": sh.name or sid,
                "kind": getattr(sh, "kind", "shared"),
                "region": getattr(sh, "region", None),
                "status": sh_status,
                "status_source": sh_source,
                "status_reason": sh_reason,
                "apps_using": sorted(shared_apps.get(nid, set())),
                "app_count": len(shared_apps.get(nid, set())),
                "problem_id": problem_roots.get(nid),
            }
        )

    links_out: list[dict[str, Any]] = []
    for nid, apps in sorted(shared_apps.items()):
        for aid in sorted(apps):
            if aid in inv.apps:
                links_out.append(
                    {
                        "src": f"app:{aid}",
                        "dst": nid,
                        "kind": "uses",
                        "problem_id": problem_roots.get(nid),
                    }
                )
    for aid, app_file in sorted(inv.apps.items()):
        for dep_app in getattr(app_file, "depends_on_apps", []) or []:
            if dep_app in inv.apps:
                links_out.append(
                    {
                        "src": f"app:{aid}",
                        "dst": f"app:{dep_app}",
                        "kind": "depends_on_app",
                        "problem_id": None,
                    }
                )

    return {"apps": apps_out, "shared": shared_out, "links": links_out}
