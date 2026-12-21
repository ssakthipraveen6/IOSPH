"""Data readiness: for every data source, is it flowing, and if not, why not.

Each source says which views need it, how to tell it is configured, which secret it reads
and which metric (or log table) proves that data arrives. ``evaluate`` turns that into one
state per source and app:

    off             switched off on the Features page
    not_configured  a setting or an inventory value is missing or still a placeholder
    secret_missing  the secret it needs cannot be read (only checked when data is missing)
    error           the collector runs but the target refused (e.g. pack_up = 0 with a reason)
    no_data         configured, but no sample has ever arrived in the look-back window
    stale           samples stopped more than 3 collection intervals ago
    ok              fresh data

Used by GET /api/readiness, the Data readiness view, empty tiles and ``sentinel readiness``.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
import logging
import re
import threading
import time
from typing import Any

from sentinel.config import Settings
from sentinel.inventory.loader import Inventory
from sentinel.setup_check import PLACEHOLDER
from sentinel.timeutil import iso_utc as _iso

logger = logging.getLogger(__name__)

STATES = ("off", "not_configured", "secret_missing", "error", "no_data", "stale", "ok")
# Worst first: the view-level summary shows the worst state of the sources it needs.
_SEVERITY = {"not_configured": 0, "secret_missing": 1, "error": 2, "no_data": 3, "stale": 4, "off": 5, "ok": 6}
LOOKBACK = "6h"


@dataclass(frozen=True)
class SourceSpec:
    id: str
    label: str
    views: tuple[str, ...]
    metric: str | None  # regex of metric names whose newest sample proves data arrives; None = checked another way
    interval_s: int
    switch: tuple[str, str] | None
    apps: Callable[[Inventory], list[str]]  # apps that need this source; [] = not used
    config: Callable[[Settings, Inventory, str | None], str | None]  # reason when not configured (per app)
    fix: str
    per_app: bool = True
    secrets: Callable[[Settings, Inventory], list[str]] = lambda _s, _i: []


@dataclass
class SourceState:
    source: str
    label: str
    app: str | None
    state: str
    reason: str
    fix: str
    views: list[str]
    last_data: str | None = None
    demo: bool = False
    detail: dict[str, Any] = field(default_factory=dict)


def _apps_with(kinds: Iterable[str]) -> Callable[[Inventory], list[str]]:
    wanted = set(kinds)

    def pick(inv: Inventory) -> list[str]:
        return sorted(
            a for a, app in inv.apps.items()
            if app.enabled and any(c.kind in wanted and c.enabled for c in app.components)
        )
    return pick


def _apps_with_hosts(inv: Inventory) -> list[str]:
    out = []
    for a, app in inv.apps.items():
        if not app.enabled:
            continue
        if any(c.kind == "server" and c.hosts for c in app.components) or any(g.hosts for g in app.node_groups):
            out.append(a)
    return sorted(out)


def _apps_with_pack(inv: Inventory) -> list[str]:
    return sorted(a for a, app in inv.apps.items() if app.enabled and app.pack)


def _apps_with_probe(inv: Inventory) -> list[str]:
    return sorted(
        a for a, app in inv.apps.items()
        if app.enabled and (app.probe or any(getattr(c, "probe", None) for c in app.components))
    ) or _apps_with_hosts(inv)


def _global(_inv: Inventory) -> list[str]:
    """Global sources are evaluated once; their Settings check happens in ``config``."""
    return ["*"]


def _placeholder_hosts(kinds: Iterable[str]) -> Callable[[Settings, Inventory, str | None], str | None]:
    wanted = set(kinds)

    def check(_s: Settings, inv: Inventory, only: str | None) -> str | None:
        for a, app in sorted(inv.apps.items()):
            if only is not None and a != only:
                continue
            for c in app.components:
                if c.kind in wanted:
                    bad = [h for h in c.hosts if PLACEHOLDER.search(h)]
                    if bad:
                        return f"{a}.yaml component {c.id}: host is still a placeholder ({bad[0]})"
                    if not c.hosts and c.kind != "avi_vs":
                        return f"{a}.yaml component {c.id}: no hosts"
        return None
    return check


def _setting(name: str, what: str) -> Callable[[Settings, Inventory, str | None], str | None]:
    def check(s: Settings, _i: Inventory, _app: str | None = None) -> str | None:
        val = getattr(s, name, None)
        if not val:
            return f"SENTINEL_{name.upper()} is not set ({what})"
        if isinstance(val, str) and PLACEHOLDER.search(val):
            return f"SENTINEL_{name.upper()} is still a placeholder ({val})"
        if isinstance(val, list) and any(isinstance(v, str) and PLACEHOLDER.search(v) for v in val):
            return f"SENTINEL_{name.upper()} still has a placeholder"
        return None
    return check


def _none(_s: Settings, _i: Inventory, _app: str | None = None) -> str | None:
    return None


def _component_secrets(kinds: Iterable[str]) -> Callable[[Settings, Inventory], list[str]]:
    wanted = set(kinds)

    def pick(_s: Settings, inv: Inventory) -> list[str]:
        return sorted({c.secret for c in inv.components.values() if c.kind in wanted and c.secret and c.enabled})
    return pick


def _for_app(inventory: Inventory, app: str | None) -> Inventory:
    """What one app's row may look at: that app's own components, plus the shared items.

    Without this, a missing secret of any app (even one switched off) was reported on
    every app's row, e.g. 'aquasec-db-readonly' on SonarQube's "Database receivers".
    """
    if app is None:
        return inventory
    prefix = f"{app}/"
    return replace(
        inventory,
        apps={a: f for a, f in inventory.apps.items() if a == app},
        components={cid: c for cid, c in inventory.components.items() if cid.startswith(prefix)},
    )


def _shared_secret(kind: str) -> Callable[[Settings, Inventory], list[str]]:
    return lambda _s, inv: sorted({i.secret for i in inv.shared.values() if i.kind == kind and i.secret})


def _ldap_config(s: Settings, inv: Inventory, app: str | None = None) -> str | None:
    return _setting("ldap_url", "sign-in and LDAP checks")(s, inv, app)


SOURCES: tuple[SourceSpec, ...] = (
    SourceSpec(
        "host_agents", "Host agents (OpenTelemetry collector)",
        ("home", "infrastructure", "apps", "hosts", "capacity", "collectors", "estate", "correlation", "problems", "metrics", "anomalies",
         "alert-rules", "management", "leadership"),
        "system_cpu_time(_seconds_total)?|system_cpu_utilization(_ratio)?", 60, ("collector", "otel"), _apps_with_hosts,
        _setting("ingest_vip", "where agents send data"),
        "Roll out the agent to the app's servers (pre-req/02-agent-and-probe/) and open the agent → gateway flow on 4318.",
    ),
    SourceSpec(
        "probe", "sentinel-probe (localhost, NAS, files, connections)",
        ("network-edge", "storage", "changes", "inventory", "correlation", "security"),
        "sentinel_probe_up", 60, ("collector", "otel"), _apps_with_probe, _none,
        "Install sentinel-probe with the agent (sentinel agents render writes probe.json).",
    ),
    SourceSpec(
        "logs", "Logs (ClickHouse)", ("logs", "insights", "apps"),
        None, 60, ("collector", "otel"), _apps_with_hosts,
        _setting("clickhouse_nodes", "where logs are stored"),
        "Check the gateway → ClickHouse flow (8443/9440) and the agents' log receivers.",
    ),
    SourceSpec(
        "url_checks", "URL checks", ("health-checks", "apps", "home", "management", "leadership", "status"),
        "url_up", 60, None, _apps_with(["url"]), _placeholder_hosts(["url"]),
        "Fill the url component's hosts in the app YAML and open SENTINEL → URL on 443.",
    ),
    SourceSpec(
        "packs", "App API (pack)", ("apps", "versions", "licences", "management", "jenkins", "reports"),
        "pack_up", 300, None, _apps_with_pack, _none,
        "Set the app's API URL and token secret in its YAML (secret: / endpoints:).",
        secrets=_component_secrets(["url", "server"]),
    ),
    SourceSpec(
        "databases", "Database receivers", ("databases", "apps"),
        "postgresql_backends", 60, ("collector", "postgres"), _apps_with(["database"]),
        _placeholder_hosts(["database"]),
        "Create the read-only monitoring user and its CyberArk secret; open gateway → DB 5432.",
        secrets=_component_secrets(["database"]),
    ),
    SourceSpec(
        "avi", "Avi virtual services", ("network-edge", "apps", "correlation"),
        "avi_vs_up", 60, ("collector", "avi"), _apps_with(["avi_vs"]),
        _setting("avi_url", "Avi Controller URL"),
        "Set SENTINEL_AVI_URL and the Avi read-only user secret; open SENTINEL → controller 443.",
        secrets=lambda s, _i: [x for x in (s.avi_user_secret, s.avi_password_secret) if x],
    ),
    SourceSpec(
        "avi_members", "Avi pool members (discovered links)", ("inventory", "estate", "correlation"),
        None, 900, ("collector", "avi_members"), _apps_with(["avi_vs"]),
        _setting("avi_url", "Avi Controller URL"),
        "Name the virtual service in the avi_vs component's hosts so pool discovery can find it.",
    ),
    SourceSpec(
        "nas", "NAS shares", ("storage", "capacity", "apps"),
        "nas_used_bytes", 300, ("collector", "nas"), _apps_with(["nas_share"]),
        _placeholder_hosts(["nas_share"]),
        "Fill the export path of each nas_share; set SENTINEL_NAS_REST_URL, or protocol: snmp with the community in the share's secret.",
        secrets=lambda s, inv: sorted(
            set(_shared_secret("nas_filer")(s, inv))
            | {c.secret for c in inv.components.values() if c.kind == "nas_share" and c.protocol == "snmp" and c.secret}
        ),
    ),
    SourceSpec(
        "kubernetes", "Kubernetes clusters", ("kubernetes", "apps", "capacity"),
        "kube_node_status_condition|k8s_node_condition_ready", 60, ("collector", "k8s"), _apps_with(["k8s_cluster"]), _none,
        "Install the cluster collector with deploy Helm values (sentinel ingest token as a K8s Secret).",
        per_app=False,
    ),
    SourceSpec(
        "connections", "Server connections (probe)", ("inventory", "estate", "correlation"),
        None, 300, ("collector", "connections"), _apps_with_hosts, _none,
        "Probe config connections: true (default) and probe → SENTINEL API 443.",
        per_app=False,
    ),
    SourceSpec(
        "traces", "Application traces", ("tracing",),
        "traces_span_metrics_calls(_total)?", 60, ("collector", "traces"),
        lambda inv: sorted(
            a for a, app in inv.apps.items()
            if app.enabled and getattr(app, "tracing", None) is not None and app.tracing.enabled
        ),
        _none,
        "Add the Java agent options from 'sentinel agents render-tracing' through a change, then restart the app.",
    ),
    SourceSpec(
        "journeys", "Golden journeys", ("health-checks",),
        "journey_up", 300, ("collector", "journeys"),
        lambda inv: sorted(a for a, app in inv.apps.items() if app.enabled and any(j.enabled for j in app.journeys)),
        _none,
        "Check the journey's URLs and secrets; open SENTINEL → app 443. The failed step is on Health checks → Journeys.",
    ),
    SourceSpec(
        "servicenow", "ServiceNow changes and incidents", ("changes", "problems", "actions", "correlation", "maintenance", "leadership"),
        None, 300, None, _global, _setting("servicenow_url", "ServiceNow instance"),
        "Set SENTINEL_SERVICENOW_URL and the integration user's secret.", per_app=False,
        secrets=lambda s, _i: [x for x in (s.servicenow_user_secret, s.servicenow_password_secret) if x],
    ),
    SourceSpec(
        "jira", "Jira open issues", ("problems",),
        "sentinel_issues_sync_jira", 900, ("collector", "jira"),
        lambda inv: sorted(a for a, app in inv.apps.items()
                           if app.enabled and app.issues.jira and (app.issues.jira.project or app.issues.jira.jql)),
        _setting("jira_url", "Jira base URL"),
        "Set SENTINEL_JIRA_URL and the token secret (read access to the project); open SENTINEL → Jira 443.",
        secrets=lambda s, _i: [x for x in (s.jira_token_secret, s.jira_user_secret if s.jira_auth == "basic" else "") if x],
    ),
    SourceSpec(
        "github", "GitHub open issues", ("problems",),
        "sentinel_issues_sync_github", 900, ("collector", "github"),
        lambda inv: sorted(a for a, app in inv.apps.items() if app.enabled and app.issues.github and app.issues.github.repos),
        _setting("github_api_url", "GitHub API URL"),
        "Set SENTINEL_GITHUB_API_URL and a token with read access to the repositories' issues.",
        secrets=lambda s, _i: [s.github_token_secret] if s.github_token_secret else [],
    ),
    SourceSpec(
        "dynatrace", "Dynatrace problems (optional)", ("alerts",),
        "sentinel_dynatrace_open_problems", 300, ("collector", "dynatrace"),
        lambda inv: sorted(a for a, app in inv.apps.items() if app.enabled and app.dynatrace.management_zones),
        _setting("dynatrace_url", "Dynatrace environment URL"),
        "Set SENTINEL_DYNATRACE_URL and an API token (scope problems.read); open SENTINEL → Dynatrace 443.",
        per_app=False,
        secrets=lambda s, _i: [s.dynatrace_token_secret] if s.dynatrace_token_secret else [],
    ),
    SourceSpec(
        "ldap", "LDAP sign-in", ("settings", "access-audit"), None, 0, None, _global,
        _ldap_config, "Set SENTINEL_LDAP_URL (ldaps://...:636) and the bind account.", per_app=False,
    ),
    SourceSpec(
        "smtp", "E-mail (alerts and reports)", ("alerts", "reports"), None, 0, None, _global,
        _setting("smtp_host", "mail relay"), "Set SENTINEL_SMTP_HOST and open SENTINEL → relay 25/587.", per_app=False,
    ),
    SourceSpec(
        "ai", "AI endpoint (log analysis)", ("ask", "logs"), None, 0, None, _global,
        _setting("ai_base_url", "internal OpenAI-compatible API"),
        "Set SENTINEL_AI_BASE_URL and the AI key secret.", per_app=False,
        secrets=lambda s, _i: [s.ai_key_secret] if s.ai_base_url and s.ai_key_secret else [],
    ),
)

SOURCE_BY_ID = {s.id: s for s in SOURCES}


def views_map() -> dict[str, list[str]]:
    """view id -> source ids it needs."""
    out: dict[str, list[str]] = {}
    for src in SOURCES:
        for v in src.views:
            out.setdefault(v, []).append(src.id)
    return out


# ---------------------------------------------------------------------------------------
# Evidence: newest sample per (metric, app), pack errors, jobs not configured, log apps.

@dataclass
class Evidence:
    newest: dict[tuple[str, str], float] = field(default_factory=dict)  # (metric, app or "*") -> unix ts
    errors: dict[tuple[str, str], str] = field(default_factory=dict)  # (metric, app) -> reason class
    jobs_not_configured: set[str] = field(default_factory=set)
    newest_link: dict[str, float] = field(default_factory=dict)  # discovered link source -> unix ts
    log_apps: dict[str, int] | None = None  # app -> lines in the last 30 min; None = store not asked/down
    log_schema: dict[str, bool] | None = None  # ClickHouseLogStore.schema_status(); None = not a ClickHouse store
    store_down: bool = False


def gather_evidence(metrics: Any, session_factory: Any = None, log_store: Any = None, now: datetime | None = None) -> Evidence:
    """Ask the stores once for everything ``evaluate`` needs."""
    from sentinel.stores.metrics import StoreUnavailable

    now = now or datetime.now(timezone.utc)
    ev = Evidence()
    joined = "|".join(f"(?:{s.metric})" for s in SOURCES if s.metric)
    try:
        q = f'max by (__name__, sentinel_app) (tlast_over_time({{__name__=~"{joined}"}}[{LOOKBACK}]) keep_metric_names)'
        for smp in metrics.instant(q):
            name = smp.labels.get("__name__", "")
            app = smp.labels.get("sentinel_app") or "*"
            ev.newest[(name, app)] = max(ev.newest.get((name, app), 0.0), float(smp.value))
            ev.newest[(name, "*")] = max(ev.newest.get((name, "*"), 0.0), float(smp.value))
        for smp in metrics.instant('max by (sentinel_app, reason) (last_over_time(pack_up_reason[15m]))'):
            ev.errors[("pack_up", smp.labels.get("sentinel_app", "*"))] = smp.labels.get("reason", "error")
        for smp in metrics.instant('max by (sentinel_app) (last_over_time(pack_up[15m]))'):
            app = smp.labels.get("sentinel_app", "*")
            if float(smp.value) >= 1.0:
                ev.errors.pop(("pack_up", app), None)
        for smp in metrics.instant('max by (job) (last_over_time(sentinel_job_state{state="not_configured"}[1h]))'):
            ev.jobs_not_configured.add(smp.labels.get("job", ""))
    except StoreUnavailable:
        ev.store_down = True
    except Exception:  # a store that answers oddly must not break the page
        logger.exception("readiness: metrics evidence failed")
        ev.store_down = True

    if session_factory is not None:
        try:
            from sqlalchemy import func, select

            from sentinel.inventory.links import DiscoveredLinkRow

            with session_factory() as s:
                for src, last in s.execute(
                    select(DiscoveredLinkRow.source, func.max(DiscoveredLinkRow.last_seen)).group_by(DiscoveredLinkRow.source)
                ).all():
                    if last is not None:
                        ts = last if last.tzinfo else last.replace(tzinfo=timezone.utc)
                        ev.newest_link[src] = ts.timestamp()
        except Exception:
            logger.exception("readiness: discovered links query failed")

    if log_store is not None:
        try:
            from datetime import timedelta

            from sentinel.stores.logs import LogQuery

            facets = log_store.facets(LogQuery(start=now - timedelta(minutes=30), end=now), top=500)
            ev.log_apps = {a: n for a, n in facets.get("app", [])}
        except Exception:
            ev.log_apps = None
        real = getattr(log_store, "_real", log_store)  # EnvRoutedLogStore wraps the real store
        if hasattr(real, "schema_status"):
            try:
                ev.log_schema = real.schema_status()
            except Exception:
                logger.exception("readiness: log table check failed")
    return ev


# ---------------------------------------------------------------------------------------

_SECRET_CACHE: dict[str, tuple[float, bool]] = {}
_SECRET_LOCK = threading.Lock()
_SECRET_TTL_S = 600.0


def secret_readable(name: str, fetch: Callable[[str], str] | None) -> bool | None:
    """True/False when the secret was (not) readable, None when no fetcher. Cached 10 min."""
    if fetch is None:
        return None
    now = time.monotonic()
    with _SECRET_LOCK:
        hit = _SECRET_CACHE.get(name)
        if hit and now - hit[0] < _SECRET_TTL_S:
            return hit[1]
    try:
        ok = bool(fetch(name))
    except Exception:
        ok = False
    with _SECRET_LOCK:
        _SECRET_CACHE[name] = (now, ok)
    return ok


def _ago(seconds: float) -> str:
    if seconds < 120:
        return f"{int(seconds)} s"
    if seconds < 7200:
        return f"{int(seconds // 60)} min"
    return f"{seconds / 3600:.1f} h"


def evaluate(
    settings: Settings,
    inventory: Inventory,
    evidence: Evidence,
    switches: Any = None,
    fetch_secret: Callable[[str], str] | None = None,
    now: datetime | None = None,
    demo: bool = False,
) -> list[SourceState]:
    """One state per (source, app) for the sources this inventory uses."""
    now = now or datetime.now(timezone.utc)
    now_ts = now.timestamp()
    out: list[SourceState] = []
    for src in SOURCES:
        apps = src.apps(inventory)
        if not apps:
            continue
        targets: list[str | None] = list(apps) if (src.per_app and apps != ["*"]) else [None]

        def emit(app: str | None, state: str, reason: str, last: float | None = None, **detail: Any) -> None:
            out.append(SourceState(
                source=src.id, label=src.label, app=app, state=state, reason=reason, fix=src.fix,
                views=list(src.views), last_data=_iso(last), demo=demo, detail=detail,
            ))

        if demo:
            for app in targets:
                emit(app, "ok", "Demo data (stg_demo)", now_ts)
            continue
        if src.switch and switches is not None and not switches.is_on(*src.switch):
            for app in targets:
                emit(app, "off", f"Switched off on the Features page ({src.switch[0]} {src.switch[1]})")
            continue
        for app in targets:
            cfg_reason = src.config(settings, inventory, app)
            if cfg_reason:
                emit(app, "not_configured", cfg_reason)
                continue
            state, reason, last = _data_state(src, app, evidence, now_ts)
            if state in ("no_data", "stale"):
                names = src.secrets(settings, _for_app(inventory, app))
                missing = [n for n in names if secret_readable(n, fetch_secret) is False]
                if missing:
                    state, reason = "secret_missing", f"Secret '{missing[0]}' cannot be read from the secret store"
            emit(app, state, reason, last)
    return out


def _data_state(src: SourceSpec, app: str | None, ev: Evidence, now_ts: float) -> tuple[str, str, float | None]:
    if src.id == "servicenow":
        if "sync_changes" in ev.jobs_not_configured:
            return "not_configured", "The change sync job reports ServiceNow is not configured", None
        return "ok", "Configured; the change sync runs every 5 minutes", None
    if src.interval_s == 0:  # settings-only sources: configured is all we can say here
        return "ok", "Configured", None
    if src.id in ("avi_members", "connections"):
        link_src = "avi" if src.id == "avi_members" else "probe"
        last = ev.newest_link.get(link_src)
        if last is None:
            return "no_data", f"No {link_src} links discovered yet", None
        age = now_ts - last
        if age > 3 * src.interval_s:
            return "stale", f"Last link seen {_ago(age)} ago", last
        return "ok", f"Links seen {_ago(age)} ago", last
    if src.id == "logs":
        if ev.log_apps is None:
            return "no_data", "Log store not reachable or not asked", None
        n = ev.log_apps.get(app or "", 0) if app else sum(ev.log_apps.values())
        if n == 0:
            return "no_data", "No log lines in the last 30 minutes", None
        schema = ev.log_schema
        if schema and schema.get("enabled") and not (schema.get("columns") and schema.get("rollup")):
            return (
                "not_configured",
                "SENTINEL_LOGS_STORED_COLUMNS is on but the log table additions are missing "
                "(run infra/pre-req/03-clickhouse-rhel/sql/apply-otel-logs-additions.sh on ch1); "
                f"log search still works the slower way. {n} log lines in the last 30 minutes",
                now_ts,
            )
        return "ok", f"{n} log lines in the last 30 minutes", now_ts
    if ev.store_down:
        return "no_data", "Metrics store (VictoriaMetrics) not reachable", None
    assert src.metric is not None
    pattern = re.compile(src.metric)
    key_app = app or "*"
    err = next((r for (m, a), r in ev.errors.items() if a == key_app and pattern.fullmatch(m)), None)
    last = max((ts for (m, a), ts in ev.newest.items() if a == key_app and pattern.fullmatch(m)), default=None)
    if err:
        return "error", f"The collector reaches the target but it fails ({err})", last
    if last is None:
        return "no_data", f"No samples in the last {LOOKBACK}", None
    age = now_ts - last
    if age > 3 * src.interval_s:
        return "stale", f"Last sample {_ago(age)} ago", last
    return "ok", f"Last sample {_ago(age)} ago", last


def summary(states: list[SourceState]) -> dict[str, Any]:
    """Counts by state and the worst state per view (for the sidebar and empty tiles)."""
    counts = {s: 0 for s in STATES}
    worst_by_source: dict[str, SourceState] = {}
    for st in states:
        counts[st.state] += 1
        cur = worst_by_source.get(st.source)
        if cur is None or _SEVERITY[st.state] < _SEVERITY[cur.state]:
            worst_by_source[st.source] = st
    views: dict[str, dict[str, Any]] = {}
    for view, srcs in views_map().items():
        worst: SourceState | None = None
        for sid in srcs:
            st = worst_by_source.get(sid)
            if st is None or st.state == "off":
                continue
            if worst is None or _SEVERITY[st.state] < _SEVERITY[worst.state]:
                worst = st
        if worst is not None:
            views[view] = {"state": worst.state, "source": worst.source, "label": worst.label,
                           "app": worst.app, "reason": worst.reason}
    sources = {sid: {"state": st.state, "reason": st.reason, "label": st.label, "app": st.app}
               for sid, st in worst_by_source.items()}
    return {"counts": counts, "views": views, "sources": sources}


def to_dicts(states: list[SourceState]) -> list[dict[str, Any]]:
    return [asdict(s) for s in states]


def render_markdown(states: list[SourceState]) -> str:
    lines = ["| Source | App | State | Reason | Fix |", "|---|---|---|---|---|"]
    for st in sorted(states, key=lambda x: (_SEVERITY[x.state], x.source, x.app or "")):
        lines.append(f"| {st.label} | {st.app or 'all'} | {st.state} | {st.reason} | {st.fix} |")
    return "\n".join(lines) + "\n"


def render_text(states: list[SourceState]) -> str:
    if not states:
        return "Data readiness: no sources in use."
    width = max(len(s.label) for s in states)
    lines = []
    for st in sorted(states, key=lambda x: (_SEVERITY[x.state], x.source, x.app or "")):
        lines.append(f"{st.state:<15} {st.label:<{width}}  {st.app or 'all':<20} {st.reason}")
        if st.state not in ("ok", "off"):
            lines.append(f"{'':<15} fix: {st.fix}")
    bad = sum(1 for s in states if s.state not in ("ok", "off"))
    lines.append(f"{bad} source(s) need attention.")
    return "\n".join(lines)
