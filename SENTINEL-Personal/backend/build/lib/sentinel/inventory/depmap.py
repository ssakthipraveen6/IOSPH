"""The dependency map: apps, components, servers, Avi virtual services, NAS exports and shared items.

``DependencyGraph`` (graph.py) only knows the ``depends_on`` lines between components.
The dependency map adds what the YAML and hosts files already say about real infrastructure,
plus links that SENTINEL discovers itself:

    app:<app>            --has-------> <app>/<component>, group:<app>/<group>
    app:<app>            --uses------> shared/<id>                 (app ``shared:``)
    <app>/<component>    --depends_on> <component> | shared/<id>   (``depends_on:``)
    <app>/<component>    --runs_on---> host:<name>                 (server / database hosts)
    group:<app>/<group>  --runs_on---> host:<name>                 (node group hosts)
    <app>/<avi_vs>       --fronted_by> avi:<virtual service>
    avi:<vs>             --routes_to-> host:<name>                 (discovered: Avi pool members)
    <app>/<nas_share>    --exports---> nas:<export path>
    nas:<export path>    --hosted_on-> shared/<filer>              (the share's depends_on)
    host:<name>          --mounts----> <app>/<nas_share>           (probe nas_paths / mounted_by)
    host:<a>             --connects_to> host:<b> | avi:<vs> | ip:<x>  (discovered: probe TCP connections)
    k8s:<cluster>/<ns>   --mounts----> nas:<export path>           (discovered: Kubernetes NFS volumes)
    <app>/<k8s_cluster>  --runs_on---> k8s:<cluster>/<ns>          (``namespaces:`` on the component)
    <app>/<comp>         --calls-----> <app>/<comp> | host:<x>     (discovered: trace service map)

``has_address`` links (avi:<vs> -> ip:<vip>) are stored with the discovered links but are an
address book for the probe connections, not a dependency, so the map leaves them out.

Every edge points from the user of something to the thing it needs, so "everything X
needs" is a forward walk and "everything that breaks if X breaks" is a backward walk.
Each link keeps where it came from (yaml, hosts_file, probe, avi ...), a confidence and,
for discovered links, when it was last seen.
"""
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import threading
from typing import Iterable

from sentinel.inventory.loader import Inventory

NodeKind = str  # app | component | group | host | avi | nas | shared | k8s | ip

# Discovered link kinds that are look-ups, not dependencies.
NOT_DEPENDENCIES = {"has_address"}

# Component kinds whose ``hosts`` are server names.
_HOST_KINDS = {"server", "database"}


@dataclass(frozen=True)
class Link:
    """One edge of the dependency map."""

    src: str
    dst: str
    kind: str
    source: str = "yaml"
    confidence: float = 1.0
    last_seen: datetime | None = None


@dataclass
class Node:
    id: str
    kind: NodeKind
    label: str
    app: str | None = None
    declared: bool = True  # False for a host only seen by discovery


def host_node(name: str) -> str:
    return f"host:{name.strip().lower()}"


def avi_node(vs: str) -> str:
    return f"avi:{vs.strip()}"


def k8s_node(cluster: str, namespace: str) -> str:
    return f"k8s:{cluster.strip()}/{namespace.strip()}"


def nas_node(path: str) -> str:
    p = path.strip()
    if p.upper().startswith("FILL:"):
        p = p[5:]
    return f"nas:{p.rstrip('/') or '/'}"


@dataclass
class DependencyMap:
    nodes: dict[str, Node] = field(default_factory=dict)
    links: list[Link] = field(default_factory=list)
    # Discovered links that were dropped because they were too old.
    stale: list[Link] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._fwd: dict[str, set[str]] = defaultdict(set)
        self._rev: dict[str, set[str]] = defaultdict(set)
        self._by_pair: dict[tuple[str, str], Link] = {}
        for ln in self.links:
            self._index(ln)

    # -- building -------------------------------------------------------------------------
    def _index(self, ln: Link) -> None:
        self._fwd[ln.src].add(ln.dst)
        self._rev[ln.dst].add(ln.src)
        prev = self._by_pair.get((ln.src, ln.dst))
        if prev is None or ln.confidence > prev.confidence:
            self._by_pair[(ln.src, ln.dst)] = ln

    def add_node(self, node_id: str, kind: NodeKind, label: str, app: str | None = None, declared: bool = True) -> None:
        if node_id not in self.nodes:
            self.nodes[node_id] = Node(node_id, kind, label, app, declared)

    def add_link(self, ln: Link) -> None:
        if (ln.src, ln.dst) in self._by_pair and self._by_pair[(ln.src, ln.dst)].source == ln.source:
            return
        self.links.append(ln)
        self._index(ln)

    # -- queries --------------------------------------------------------------------------
    def node_for(self, item_id: str) -> str | None:
        """Map node for an alert's component id ("app", "app/comp", "app/group", "shared/x")."""
        if item_id in self.nodes:
            return item_id
        if f"app:{item_id}" in self.nodes:
            return f"app:{item_id}"
        if "/" in item_id:
            app, rest = item_id.split("/", 1)
            if f"group:{app}/{rest}" in self.nodes:
                return f"group:{app}/{rest}"
        return None

    def _walk(self, start: str, adj: dict[str, set[str]], stop_at_apps: bool = False) -> set[str]:
        seen: set[str] = set()
        queue = deque(adj.get(start, ()))
        while queue:
            cur = queue.popleft()
            if cur in seen or cur == start:
                continue
            seen.add(cur)
            if stop_at_apps and cur.startswith("app:"):
                continue
            queue.extend(adj.get(cur, ()))
        return seen

    def needs(self, node: str) -> set[str]:
        """Everything ``node`` needs, directly or through other items."""
        return self._walk(node, self._fwd)

    def direct_needs(self, node: str) -> set[str]:
        return set(self._fwd.get(node, ()))

    def needed_by(self, node: str) -> set[str]:
        """Everything that needs ``node`` (what breaks if it breaks)."""
        return self._walk(node, self._rev)

    def apps_using(self, node: str, through_apps: bool = True) -> set[str]:
        """Apps that need ``node``. With through_apps=False an app that only needs it through
        another app (``depends_on_apps``) is left out: those are the apps that use it directly."""
        out = {n[4:] for n in self._walk(node, self._rev, stop_at_apps=not through_apps) if n.startswith("app:")}
        if node.startswith("app:"):
            out.add(node[4:])
        return out

    def link(self, src: str, dst: str) -> Link | None:
        return self._by_pair.get((src, dst))

    def auto_shared(self, kinds: Iterable[str] = ("host", "avi", "nas")) -> dict[str, list[str]]:
        """Nodes of these kinds that two or more apps use: shared without being in shared.yaml."""
        wanted = set(kinds)
        out: dict[str, list[str]] = {}
        for nid, node in self.nodes.items():
            if node.kind not in wanted:
                continue
            apps = self.apps_using(nid, through_apps=False)
            if len(apps) >= 2:
                out[nid] = sorted(apps)
        return out

    def to_dict(self) -> dict:
        return {
            "nodes": [
                {"id": n.id, "kind": n.kind, "label": n.label, "app": n.app, "declared": n.declared}
                for n in sorted(self.nodes.values(), key=lambda n: n.id)
            ],
            "links": [
                {
                    "from": ln.src, "to": ln.dst, "kind": ln.kind, "source": ln.source,
                    "confidence": ln.confidence,
                    "last_seen": ln.last_seen.isoformat() if ln.last_seen else None,
                }
                for ln in self.links
            ],
        }


def _probe_mounts(app_file, item) -> bool:
    """True when the item's probe (or the app's) lists NAS paths to check."""
    probe = getattr(item, "probe", None) or app_file.probe
    return bool(probe and probe.nas_paths)


def build_dependency_map(
    inventory: Inventory,
    discovered: Iterable[Link] = (),
    now: datetime | None = None,
    max_age_days: int = 7,
) -> DependencyMap:
    """Build the dependency map from the inventory plus discovered links."""
    g = DependencyMap()
    for sid, item in inventory.shared.items():
        g.add_node(f"shared/{sid}", "shared", item.name)

    for app_id, app in inventory.apps.items():
        app_node = f"app:{app_id}"
        g.add_node(app_node, "app", app.name, app_id)
        for sid in app.shared:
            if f"shared/{sid}" in g.nodes:
                g.add_link(Link(app_node, f"shared/{sid}", "uses"))
        for dep in app.depends_on_apps:
            g.add_node(f"app:{dep}", "app", dep, dep)
            g.add_link(Link(app_node, f"app:{dep}", "depends_on"))

        hosts_by_item: dict[str, list[str]] = {}
        for comp in app.components:
            cid = f"{app_id}/{comp.id}"
            g.add_node(cid, "component", comp.name, app_id)
            g.add_link(Link(app_node, cid, "has"))
            for dep in comp.depends_on:
                if dep.startswith("shared/") and dep not in g.nodes:
                    continue
                if dep not in g.nodes:
                    dep_app = dep.split("/", 1)[0]
                    g.add_node(dep, "component", dep, dep_app)
                g.add_link(Link(cid, dep, "depends_on"))
            src = "hosts_file" if comp.hosts_from else "yaml"
            if comp.kind in _HOST_KINDS:
                hosts_by_item[comp.id] = list(comp.hosts)
                for h in comp.hosts:
                    hn = host_node(h)
                    g.add_node(hn, "host", h, None)
                    g.add_link(Link(cid, hn, "runs_on", src))
            elif comp.kind == "avi_vs":
                for vs in comp.hosts or [comp.name]:
                    an = avi_node(vs)
                    g.add_node(an, "avi", vs)
                    g.add_link(Link(cid, an, "fronted_by"))
            elif comp.kind == "k8s_cluster" and comp.namespaces:
                cluster = comp.cluster_name or comp.id
                for ns in comp.namespaces:
                    kn = k8s_node(cluster, ns)
                    g.add_node(kn, "k8s", f"{cluster}/{ns}", app_id)
                    g.add_link(Link(cid, kn, "runs_on"))
            elif comp.kind == "nas_share":
                filers = [d for d in comp.depends_on if d.startswith("shared/") and d in g.nodes]
                for path in comp.hosts:
                    nn = nas_node(path)
                    g.add_node(nn, "nas", nn[4:])
                    g.add_link(Link(cid, nn, "exports"))
                    # The export lives on the filer: anything that mounts it (a server, a
                    # Kubernetes namespace) needs the filer too.
                    for f in filers:
                        g.add_link(Link(nn, f, "hosted_on"))

        comp_ids = {c.id for c in app.components}
        for grp in app.node_groups:
            gid = f"group:{app_id}/{grp.id}"
            g.add_node(gid, "group", grp.name, app_id)
            g.add_link(Link(app_node, gid, "has"))
            if grp.parent:
                parent_node = f"{app_id}/{grp.parent}" if grp.parent in comp_ids else f"group:{app_id}/{grp.parent}"
                if parent_node in g.nodes:
                    g.add_link(Link(gid, parent_node, "parent", "yaml"))
            for dep in grp.depends_on:
                if dep.startswith("shared/") and dep not in g.nodes:
                    continue
                if dep not in g.nodes:
                    dep_app = dep.split("/", 1)[0]
                    g.add_node(dep, "component", dep, dep_app)
                g.add_link(Link(gid, dep, "depends_on", "yaml"))
            hosts_by_item[grp.id] = list(grp.hosts)
            src = "hosts_file" if grp.hosts_from else "yaml"
            for h in grp.hosts:
                hn = host_node(h)
                g.add_node(hn, "host", h, None)
                g.add_link(Link(gid, hn, "runs_on", src))

        # Which servers mount each NAS share of this app.
        for comp in app.components:
            if comp.kind != "nas_share":
                continue
            cid = f"{app_id}/{comp.id}"
            if comp.mounted_by:
                for ref in comp.mounted_by:
                    for h in hosts_by_item.get(ref, []):
                        g.add_link(Link(host_node(h), cid, "mounts", "yaml"))
                continue
            items = [c for c in app.components if c.kind in _HOST_KINDS] + list(app.node_groups)
            for item in items:
                if _probe_mounts(app, item):
                    for h in item.hosts:
                        g.add_link(Link(host_node(h), cid, "mounts", "probe"))

    # Discovered links: keep the fresh ones, report the old ones as stale.
    cutoff = (now - timedelta(days=max_age_days)) if now else None
    ip_to_host = {ip: h for h, ip in inventory.host_ip.items()}
    for ln in discovered:
        if ln.kind in NOT_DEPENDENCIES:
            continue
        if cutoff and ln.last_seen and ln.last_seen < cutoff:
            g.stale.append(ln)
            continue
        dst = ln.dst
        if dst.startswith("host:") and dst[5:] in ip_to_host:
            dst = host_node(ip_to_host[dst[5:]])
        for nid in (ln.src, dst):
            if nid not in g.nodes:
                kind = nid.split(":", 1)[0] if ":" in nid else "component"
                g.add_node(nid, kind, nid.split(":", 1)[-1], None, declared=False)
        g.add_link(Link(ln.src, dst, ln.kind, ln.source, ln.confidence, ln.last_seen))
    return g


# Final plan F2 (P3): the app map and estate graph rebuild the same dependency map on every
# request. Keep the last few, keyed by the inventory object (a reload makes a new one), the
# discovered links (count and newest last_seen) and the minute, so link ageing still applies.
_DEPMAP_CACHE: "dict[tuple, tuple[Inventory, DependencyMap]]" = {}
_DEPMAP_LOCK = threading.Lock()
_DEPMAP_MAX = 8


def cached_dependency_map(
    inventory: Inventory,
    discovered: "list[Link]",
    now: datetime | None = None,
    max_age_days: int = 7,
) -> DependencyMap:
    """``build_dependency_map`` with a small cache. The result is shared: callers must not change it."""
    from datetime import timezone as _tz

    ref = now or datetime.now(_tz.utc)
    newest = max((lk.last_seen for lk in discovered if getattr(lk, "last_seen", None)), default=None)
    key = (id(inventory), len(discovered), newest, max_age_days, int(ref.timestamp() // 60))
    with _DEPMAP_LOCK:
        hit = _DEPMAP_CACHE.get(key)
    if hit is not None and hit[0] is inventory:
        return hit[1]
    built = build_dependency_map(inventory, discovered, now=now, max_age_days=max_age_days)
    with _DEPMAP_LOCK:
        if len(_DEPMAP_CACHE) >= _DEPMAP_MAX:
            _DEPMAP_CACHE.pop(next(iter(_DEPMAP_CACHE)))
        _DEPMAP_CACHE[key] = (inventory, built)
    return built
