"""Which environment (prod or staging) the current web request is looking at.

The PROD/STAG toggle in the header sends the chosen environment with every API call
(the ``X-Sentinel-Env`` header). ``EnvScopeMiddleware`` checks it against the
environments the install allows and stores it for the length of the request.
``InventoryStore.current`` then hands every endpoint an inventory that holds only
that environment's apps, components, node groups and shared items, so each screen
shows that environment's data only. Endpoints that read rows or metrics not tied to
the inventory use ``Scope`` to drop what belongs to the other environment.

Code outside a web request (the worker, the CLI, tests) has no environment set and
sees the whole inventory.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable
import weakref

if TYPE_CHECKING:
    from sentinel.inventory.loader import Inventory

ENV_HEADER = "x-sentinel-env"
DEMO_ENV = "stg_demo"
ENV_NAMES = ("prod", "staging", "stg_demo")

current_env: ContextVar[str | None] = ContextVar("sentinel_current_env", default=None)


def allowed_environments(settings: Any) -> list[str]:
    """Environments people may switch between on this install."""
    configured = [e for e in (getattr(settings, "environments", None) or []) if e in ENV_NAMES]
    base = list(dict.fromkeys(configured)) if configured else (
        ["prod", "staging"] if settings.environment == "prod" else ["staging"]
    )
    if getattr(settings, "demo_env", False):
        if DEMO_ENV not in base:
            base.append(DEMO_ENV)
    else:
        base = [e for e in base if e != DEMO_ENV]
    return base


def env_from_request(header_value: str | None, settings: Any) -> str:
    """The environment for one request: the header when allowed, else the install's first one."""
    allowed = allowed_environments(settings)
    value = (header_value or "").strip().lower()
    if value in allowed:
        return value
    if settings.environment in allowed:
        return settings.environment
    return allowed[0]


class EnvScopeMiddleware:
    """Pure ASGI middleware: sets ``current_env`` for each HTTP request."""

    def __init__(self, app: Any, settings: Any) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        raw = None
        for key, value in scope.get("headers") or []:
            if key.decode("latin-1").lower() == ENV_HEADER:
                raw = value.decode("latin-1")
                break
        token = current_env.set(env_from_request(raw, self.settings))
        try:
            await self.app(scope, receive, send)
        finally:
            current_env.reset(token)


def filter_inventory(inv: "Inventory", env: str, default_env: str) -> "Inventory":
    """A copy of ``inv`` holding only the items of ``env``.

    An item's environment is its own ``env``, else its app's ``env``, else ``default_env``.
    An app is kept when it has at least one component or node group in ``env``, or when
    the app itself belongs to ``env``.
    """
    from sentinel.inventory.loader import Inventory

    # "all" means prod and staging alike; the sample-data environment shows only its own items.
    shared = {
        sid: item for sid, item in inv.shared.items()
        if (item.env == "all" and env != DEMO_ENV) or (item.env or default_env) == env
    }
    apps = {}
    components = {}
    home_apps: set[str] = set()
    for app_id, app in inv.apps.items():
        app_env = app.env or default_env
        if app_env == env:
            home_apps.add(app_id)
        comps = [c for c in app.components if (c.env or app_env) == env]
        groups = [g for g in app.node_groups if (g.env or app_env) == env]
        if not comps and not groups and app_env != env:
            continue
        keep_ids = {c.id for c in comps}
        comps = [c.model_copy(update={"depends_on": [d for d in c.depends_on if _dep_in(d, app_id, keep_ids, inv, env, default_env, shared)]}) for c in comps]
        apps[app_id] = app.model_copy(
            update={
                "components": comps,
                "node_groups": groups,
                "shared": [s for s in app.shared if s in shared],
            }
        )
        for c in comps:
            components[f"{app_id}/{c.id}"] = c
    # Entries of the components map that no app file lists (added by tools or tests).
    derived = {f"{a}/{c.id}" for a, app in inv.apps.items() for c in app.components}
    for cid, comp in inv.components.items():
        if cid not in derived and (getattr(comp, "env", None) or default_env) == env:
            components[cid] = comp
    return Inventory(
        apps=apps, components=components, shared=shared, home_apps=home_apps,
        whole=inv, is_default_env=(env == default_env), host_os=inv.host_os, host_ip=inv.host_ip,
        correlation=inv.correlation, teams=inv.teams,
        # A golden path shows in an environment only when all of its apps are there.
        golden_paths=[p for p in inv.golden_paths if all(s in apps for s in p.steps)],
    )


def _dep_in(dep: str, app_id: str, keep_ids: set[str], inv: "Inventory", env: str, default_env: str, shared: dict) -> bool:
    if dep.startswith("shared/"):
        return dep.split("/", 1)[1] in shared
    other_app, _, comp_id = dep.partition("/")
    app = inv.apps.get(other_app)
    if app is None:
        return False
    if other_app == app_id:
        return comp_id in keep_ids
    comp = next((c for c in app.components if c.id == comp_id), None)
    return comp is not None and (comp.env or app.env or default_env) == env


_SCOPE_CACHE: weakref.WeakKeyDictionary[Any, "Scope"] = weakref.WeakKeyDictionary()
_SERIES_FILTER_CACHE: weakref.WeakKeyDictionary["Scope", list[str]] = weakref.WeakKeyDictionary()


@dataclass(eq=False)
class Scope:
    """What the current request may show, built from the (already filtered) inventory.

    Rule for data that names nothing in the inventory at all (an unknown host, CI, component or
    app): it shows only in the install's own environment, so nothing is lost and nothing shows
    twice.
    """

    apps: set[str] = field(default_factory=set)
    # Apps whose own env is the scope's environment (for app-wide alerts and CIs).
    home_apps: set[str] = field(default_factory=set)
    components: set[str] = field(default_factory=set)
    hosts: set[str] = field(default_factory=set)
    shared: set[str] = field(default_factory=set)
    cis: set[str] = field(default_factory=set)
    # The whole inventory's scope (None when this scope is the whole inventory).
    known: "Scope | None" = None
    # True when unknown data belongs here (the install's own environment).
    unknown_ok: bool = True

    @classmethod
    def of(cls, inv: "Inventory") -> "Scope":
        cached = _SCOPE_CACHE.get(inv)
        if cached is not None:
            return cached
        sc = cls._collect(inv)
        if inv.whole is not None:
            sc.known = cls._collect(inv.whole)
            sc.unknown_ok = inv.is_default_env
        try:
            _SCOPE_CACHE[inv] = sc
        except TypeError:
            pass
        return sc

    @classmethod
    def _collect(cls, inv: "Inventory") -> "Scope":
        sc = cls()
        home = inv.home_apps if inv.home_apps is not None else set(inv.apps)
        for app_id, app in inv.apps.items():
            sc.apps.add(app_id)
            if app_id in home:
                sc.home_apps.add(app_id)
                if getattr(app, "snow_ci", None):
                    sc.cis.add(app.snow_ci)
            for c in app.components:
                sc.components.add(f"{app_id}/{c.id}")
                sc.hosts.update(h for h in c.hosts)
                if c.snow_ci:
                    sc.cis.add(c.snow_ci)
            for g in app.node_groups:
                # Agents on node-group hosts stamp sentinel.component as "<app>/<group id>"
                # (collect.agent_config._find_host), so logs and series use that id.
                sc.components.add(f"{app_id}/{g.id}")
                sc.hosts.update(g.hosts)
                if g.snow_ci:
                    sc.cis.add(g.snow_ci)
        for sid, item in inv.shared.items():
            sc.shared.add(sid)
            sc.components.add(f"shared/{sid}")
            if item.snow_ci:
                sc.cis.add(item.snow_ci)
        return sc

    def _unknown(self, value: str, *sets: str) -> bool:
        """True when ``value`` is in none of the named sets of the whole inventory.

        ``demo-*`` ids are stg_demo sample rows (``sentinel demo seed``): never "unknown" real
        data, so they do not show in the install's own PROD/STG views."""
        if self.known is None or str(value).startswith("demo-"):
            return False
        return all(value not in getattr(self.known, name) for name in sets)

    def has_component(self, cid: str | None) -> bool:
        """A component id, an app id (app-wide alerts) or ``shared/<id>``."""
        if not cid:
            return False
        if cid in self.components or cid in self.home_apps:
            return True
        return self.unknown_ok and self._unknown(cid, "components", "apps")

    def has_any(self, ids: Iterable[str] | None) -> bool:
        return any(self.has_component(i) for i in (ids or []))

    def has_host(self, host: str | None) -> bool:
        if not host:
            return False
        return host in self.hosts or (self.unknown_ok and self._unknown(host, "hosts"))

    def has_app(self, app_id: str | None) -> bool:
        if not app_id:
            return False
        return app_id in self.apps or (self.unknown_ok and self._unknown(app_id, "apps"))

    def has_home_app(self, app_id: str | None) -> bool:
        """App-level data (pack facts such as version and licence) shows with the app's own env."""
        if not app_id:
            return False
        return app_id in self.home_apps or (self.unknown_ok and self._unknown(app_id, "apps"))

    def has_ci(self, ci: str | None) -> bool:
        if not ci:
            return False
        return ci in self.cis or (self.unknown_ok and self._unknown(ci, "cis"))

    def has_problem(self, root: str | None, affected: Iterable[str] | None = None) -> bool:
        return self.has_component(root) or self.has_any(affected)

    def has_maintenance(self, mw_scope: dict | None) -> bool:
        """A maintenance window: its component, else its app."""
        mw_scope = mw_scope or {}
        comp = mw_scope.get("component")
        if comp:
            return self.has_component(comp)
        return self.has_app(mw_scope.get("app"))

    def has_rule_scope(self, rule_scope: dict | None) -> bool:
        """A custom alert rule: global rules show everywhere; scoped ones with their env."""
        rule_scope = rule_scope or {}
        comp = rule_scope.get("component")
        if comp:
            return self.has_component(comp)
        app = rule_scope.get("app")
        if app:
            return self.has_app(app)
        host = rule_scope.get("host")
        if host:
            return self.has_host(host)
        return True

    def has_subject(self, subject: dict | None, problem_roots: dict[str, str] | None = None) -> bool:
        """For an approval request: its component, its problem's root, or its ServiceNow CI."""
        subject = subject or {}
        if subject.get("component_id"):
            return self.has_component(subject.get("component_id"))
        pid = subject.get("problem_id")
        if pid and problem_roots and pid in problem_roots:
            return self.has_component(problem_roots[pid])
        return self.has_ci(subject.get("cmdb_ci")) if subject.get("cmdb_ci") else self.unknown_ok


_SAFE_ID = re.compile(r"^[A-Za-z0-9_./-]+$")


def combine_selectors(selectors: list[str], extra_matcher: str | None = None) -> str:
    """Join PromQL series selectors into one VictoriaMetrics ``or`` selector string.

    VictoriaMetrics joins multiple ``extra_filters[]`` arguments with AND, whereas
    ``{a or b}`` inside a single ``extra_filters[]`` joins them with OR.
    """
    branches: list[str] = []
    for raw in selectors:
        inner = raw.strip()
        if inner.startswith("{") and inner.endswith("}"):
            inner = inner[1:-1].strip()
        if extra_matcher:
            inner = f"{inner}, {extra_matcher}" if inner else extra_matcher
        if inner:
            branches.append(inner)
    if not branches:
        return f"{{{extra_matcher}}}" if extra_matcher else "{}"
    return "{" + " or ".join(branches) + "}"


def series_filter(scope: Scope) -> list[str]:
    """VictoriaMetrics ``extra_filters`` that keep only this environment's series.

    A series belongs to the environment when its ``sentinel_component`` is one of the scope's
    components; with no component label, when its ``host_name`` (or ``host``) is one of the
    scope's hosts; with neither, when its ``sentinel_app`` is an app whose own env is this one.
    An empty scope matches nothing.
    """
    cached = _SERIES_FILTER_CACHE.get(scope)
    if cached is not None:
        return list(cached)
    comps = sorted(c for c in scope.components | scope.home_apps if _SAFE_ID.match(c))
    hosts = sorted(h for h in scope.hosts if _SAFE_ID.match(h))
    home = sorted(a for a in scope.home_apps if _SAFE_ID.match(a))
    filters = [f'{{sentinel_component=~"{"|".join(comps) or "__none__"}"}}']
    if home:
        # App-level series (app packs) carry only sentinel_app: they follow the app's own env.
        filters.append(f'{{sentinel_component="",host_name="",host="",sentinel_app=~"{"|".join(home)}"}}')
    if hosts:
        joined = "|".join(hosts)
        filters.append(f'{{sentinel_component="",host_name=~"{joined}"}}')
        filters.append(f'{{sentinel_component="",host_name="",host=~"{joined}"}}')
    if scope.unknown_ok and scope.known is not None:
        # The install's own environment also gets series that match nothing in the inventory.
        k = scope.known
        all_comps = "|".join(sorted(c for c in k.components | k.apps if _SAFE_ID.match(c))) or "__none__"
        all_hosts = "|".join(sorted(h for h in k.hosts if _SAFE_ID.match(h))) or "__none__"
        all_apps = "|".join(sorted(a for a in k.apps if _SAFE_ID.match(a))) or "__none__"
        filters.append(f'{{sentinel_component!="",sentinel_component!~"{all_comps}"}}')
        filters.append(f'{{sentinel_component="",host_name!="",host_name!~"{all_hosts}"}}')
        filters.append(f'{{sentinel_component="",host_name="",host!="",host!~"{all_hosts}"}}')
        filters.append(f'{{sentinel_component="",host_name="",host="",sentinel_app!="",sentinel_app!~"{all_apps}"}}')
        filters.append('{sentinel_component="",host_name="",host="",sentinel_app=""}')
    try:
        _SERIES_FILTER_CACHE[scope] = filters
    except TypeError:
        pass
    env_now = current_env.get()
    if env_now == DEMO_ENV:
        return [combine_selectors([f], extra_matcher=f'sentinel_env="{DEMO_ENV}"') for f in filters]
    if env_now in ("prod", "staging"):
        return [combine_selectors([f], extra_matcher=f'sentinel_env!="{DEMO_ENV}"') for f in filters]
    return list(filters)


def sample_in_scope(labels: dict, scope: Scope) -> bool:
    """For code that reads raw samples: does this series belong to the scope?"""
    comp = labels.get("sentinel_component")
    if comp:
        return scope.has_component(comp)
    host = labels.get("host_name") or labels.get("host")
    if host:
        return scope.has_host(host)
    app = labels.get("sentinel_app")
    if app:
        return scope.has_home_app(app)
    return scope.unknown_ok


def fact_in_scope(app: str | None, key: str | None, scope: Scope, everything: Scope) -> bool:
    """A pack fact (version, licence) whose key may be a host or component of either env."""
    if app and app.startswith("demo-") and app not in scope.apps:
        return False  # stg_demo sample facts never show in the real PROD/STG views
    if scope.has_host(key) or scope.has_component(key):
        return True
    if key and (key in everything.hosts or key in everything.components):
        return False  # it belongs to the other environment
    return scope.has_home_app(app)


def request_scopes(request: Any) -> tuple[Scope, Scope]:
    """(this environment's scope, the whole inventory's scope)."""
    store = request.app.state.inventory_store
    everything = getattr(store, "everything", store.current)
    return Scope.of(store.current), Scope.of(everything)


def request_scope(request: Any) -> Scope:
    """The Scope for the current request (everything when no environment is set)."""
    return Scope.of(request.app.state.inventory_store.current)


def scoped_instant(metrics: Any, query: str, scope: Scope) -> list:
    """``metrics.instant`` limited to the scope's series (server-side when the client supports it)."""
    try:
        return list(metrics.instant(query, extra_filters=series_filter(scope)))
    except TypeError:
        return [s for s in metrics.instant(query) if sample_in_scope(s.labels, scope)]


def scoped_range(metrics: Any, query: str, start: Any, end: Any, step: int, scope: Scope) -> list:
    """``metrics.range`` limited to the scope's series (server-side when the client supports it)."""
    try:
        return list(metrics.range(query, start, end, step, extra_filters=series_filter(scope)))
    except TypeError:
        return [s for s in metrics.range(query, start, end, step) if sample_in_scope(s.labels, scope)]
