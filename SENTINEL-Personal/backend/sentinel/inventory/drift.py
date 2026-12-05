"""Inventory drift: where what SENTINEL sees differs from what the YAML and hosts files say.

Correlation is only as good as the inventory, so this report lists the gaps for the team
to fix in Git:

- avi_member_not_in_inventory  a server behind an app's Avi virtual service is in no hosts file
- avi_member_other_app         a server behind app A's virtual service is listed only under other apps
- avi_vs_no_members            Avi discovery runs, but found no pool members for this virtual service
- agent_unknown_host           a host sends agent data but is in no app
- agent_never_reported         a listed host has never sent agent data
- agent_silent                 a listed host stopped sending agent data
- stale_link                   a discovered link has not been seen for link_max_age_days
- auto_shared                  two or more apps use one server, VIP or NAS export (treated as shared)
- undeclared_dependency        servers of app A connect to app B, but A's YAML does not depend on B
- unknown_peer                 2+ servers of an app talk to an address that is in no hosts file
"""
from dataclasses import asdict, dataclass
from typing import Any, Iterable, Literal

from sentinel.inventory.depmap import DependencyMap, host_node
from sentinel.inventory.loader import Inventory

Severity = Literal["warning", "info"]


@dataclass
class DriftFinding:
    kind: str
    severity: Severity
    item: str
    apps: list[str]
    detail: str
    fix: str


def declared_host_apps(inventory: Inventory) -> dict[str, set[str]]:
    """host node id -> apps whose YAML or hosts file lists the host."""
    out: dict[str, set[str]] = {}
    for app_id, app in inventory.apps.items():
        for comp in app.components:
            if comp.kind in ("server", "database"):
                for h in comp.hosts:
                    out.setdefault(host_node(h), set()).add(app_id)
        for grp in app.node_groups:
            for h in grp.hosts:
                out.setdefault(host_node(h), set()).add(app_id)
    return out


def compute_drift(inventory: Inventory, dep_map: DependencyMap, agents: Iterable[Any] = ()) -> list[DriftFinding]:
    """All drift findings, warnings first. ``agents`` are fleet rows (host, app, state)."""
    findings: list[DriftFinding] = []
    host_apps = declared_host_apps(inventory)

    # Avi virtual services: which app components front each one.
    vs_apps: dict[str, set[str]] = {}
    vs_component: dict[str, str] = {}
    for ln in dep_map.links:
        if ln.kind == "fronted_by":
            vs_apps.setdefault(ln.dst, set()).add(ln.src.split("/", 1)[0])
            vs_component.setdefault(ln.dst, ln.src)

    avi_links = [ln for ln in dep_map.links if ln.source == "avi" and ln.kind == "routes_to"]
    vs_with_members = {ln.src for ln in avi_links}
    for ln in avi_links:
        apps = sorted(vs_apps.get(ln.src, set()))
        vs = ln.src[4:]
        member = dep_map.nodes[ln.dst].label if ln.dst in dep_map.nodes else ln.dst[5:]
        owners = host_apps.get(ln.dst, set())
        if not owners:
            findings.append(DriftFinding(
                "avi_member_not_in_inventory", "warning", member, apps,
                f"{member} is a pool member of Avi virtual service {vs} but is in no hosts file.",
                f"Add {member} to hosts/{apps[0] if apps else '<app>'}.ini, or remove it from the pool.",
            ))
        elif apps and not owners & set(apps):
            findings.append(DriftFinding(
                "avi_member_other_app", "warning", member, apps,
                f"{member} sits behind {vs} ({', '.join(apps)}) but is listed only under {', '.join(sorted(owners))}.",
                "Check the pool; if the server really serves both apps, list it in both hosts files.",
            ))
    if avi_links:
        for vs_id, apps in sorted(vs_apps.items()):
            if vs_id not in vs_with_members:
                findings.append(DriftFinding(
                    "avi_vs_no_members", "info", vs_id[4:], sorted(apps),
                    f"Avi discovery found no pool members for virtual service {vs_id[4:]} ({vs_component[vs_id]}).",
                    "Check the virtual service name in the app YAML (hosts of the avi_vs component).",
                ))

    for row in agents:
        state = getattr(row, "state", None)
        host = getattr(row, "host", "")
        app = getattr(row, "app", None)
        if state == "unknown_host" and inventory.is_default_env:
            findings.append(DriftFinding(
                "agent_unknown_host", "warning", host, [],
                f"{host} sends agent data but is in no app.",
                "Add it to the right hosts/<app>.ini, or remove the agent.",
            ))
        elif state == "never_reported" and app in inventory.apps:
            findings.append(DriftFinding(
                "agent_never_reported", "info", host, [app],
                f"{host} is listed for {app} but has never sent agent data.",
                "Install the agent, or remove the host if it is gone.",
            ))
        elif state == "silent" and app in inventory.apps:
            findings.append(DriftFinding(
                "agent_silent", "warning", host, [app],
                f"{host} ({app}) stopped sending agent data.",
                "Check the host and its agent service.",
            ))

    for ln in dep_map.stale:
        findings.append(DriftFinding(
            "stale_link", "info", f"{ln.src} -> {ln.dst}", [],
            f"{ln.source} link {ln.kind} last seen {ln.last_seen.isoformat() if ln.last_seen else 'never'}; left out of the map.",
            "Nothing to do if the change was intended.",
        ))

    findings += _connection_findings(inventory, dep_map, host_apps)

    for nid, apps in sorted(dep_map.auto_shared().items()):
        node = dep_map.nodes[nid]
        findings.append(DriftFinding(
            "auto_shared", "info", node.label, apps,
            f"{node.kind} {node.label} is used by {len(apps)} apps; correlation treats it as shared.",
            "No action needed. Add it to shared.yaml only if it needs its own owner or ServiceNow CI.",
        ))

    findings.sort(key=lambda f: (f.severity != "warning", f.kind, f.item))
    return findings


def drift_to_dict(findings: list[DriftFinding]) -> list[dict]:
    return [asdict(f) for f in findings]


def _connection_findings(inventory: Inventory, dep_map: DependencyMap, host_apps: dict[str, set[str]]) -> list[DriftFinding]:
    """App-to-app traffic the YAML does not declare, and peers in no hosts file."""
    out: list[DriftFinding] = []
    pairs: dict[tuple[str, str], tuple[str, str]] = {}
    unknown: dict[str, dict[str, set[str]]] = {}
    for ln in dep_map.links:
        if ln.kind == "calls" and ln.src.startswith("app:") and ln.dst.startswith("app:"):
            # Seen in traces: app-to-app calls.
            a, b = ln.src[4:], ln.dst[4:]
            if a in inventory.apps and b not in inventory.apps[a].depends_on_apps:
                pairs.setdefault((a, b), (ln.src, ln.dst))
            continue
        if ln.kind != "connects_to":
            continue
        src_apps = host_apps.get(ln.src, set())
        if ln.dst.startswith("ip:"):
            for app in src_apps:
                unknown.setdefault(ln.dst, {}).setdefault(app, set()).add(ln.src)
            continue
        dst_apps = host_apps.get(ln.dst, set())
        if ln.dst.startswith("avi:"):
            dst_apps = {ln_.src.split("/", 1)[0] for ln_ in dep_map.links if ln_.kind == "fronted_by" and ln_.dst == ln.dst}
        if not src_apps or not dst_apps or src_apps & dst_apps:
            continue
        for a in sorted(src_apps):
            declared = set(inventory.apps[a].depends_on_apps) if a in inventory.apps else set()
            for b in sorted(dst_apps - declared):
                pairs.setdefault((a, b), (ln.src, ln.dst))
    for (a, b), (src, dst) in sorted(pairs.items()):
        src_label = dep_map.nodes[src].label if src in dep_map.nodes else src
        dst_label = dep_map.nodes[dst].label if dst in dep_map.nodes else dst
        out.append(DriftFinding(
            "undeclared_dependency", "info", f"{a} -> {b}", [a, b],
            f"{src_label} ({a}) connects to {dst_label} ({b}), but {a}.yaml has no depends_on_apps: [{b}].",
            f"Add {b} to depends_on_apps in {a}.yaml if {a} needs it, so problems in {b} show {a} at risk.",
        ))
    for ip_node, by_app in sorted(unknown.items()):
        apps = sorted(a for a, hosts in by_app.items() if len(hosts) >= 2)
        if not apps:
            continue
        n_hosts = len(set().union(*by_app.values()))
        out.append(DriftFinding(
            "unknown_peer", "info", ip_node[3:], apps,
            f"{n_hosts} servers of {', '.join(apps)} talk to {ip_node[3:]}, which is in no hosts file and is not an Avi VIP.",
            "If it is a server you own, add it to the right hosts/<app>.ini or to shared.yaml.",
        ))
    return out
