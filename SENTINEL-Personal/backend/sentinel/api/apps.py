from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.envscope import request_scope, scoped_instant, scoped_range
from sentinel.api.cache import cached_view
from sentinel.api.topology import request_states
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.health.rollup import SEVERITY_ORDER, app_status
from sentinel.inventory.loader import InventoryStore
from sentinel.packs.base import pack_for
from sentinel.packs.facts import PackFactRow
from sentinel.stores.metrics import MetricsClient, StoreUnavailable

router = APIRouter(prefix="/api/apps", tags=["apps"])

_GENERIC_SIGNALS = {
    "throughput": 'sum(rate(http_requests_total{sentinel_app="%s"}[5m]))',
    "latency_p95_ms": 'avg(url_response_ms{sentinel_app="%s"})',
    "error_rate": 'sum(rate(http_requests_total{sentinel_app="%s",status=~"5.."}[5m]))',
    "saturation": 'avg(cpu_used_pct{sentinel_app="%s"})',
}


# Labels for the size counts that packs read from each app's API.
COUNT_LABELS = {"repositories": "Repositories", "projects": "Projects", "controllers": "Controllers"}


def app_counts(session: Session, app_id: str | None = None) -> dict[str, list[dict]]:
    """Latest size counts per app: {app: [{key, label, value, updated_at}]}."""
    q = select(PackFactRow).where(PackFactRow.kind == "count")
    if app_id is not None:
        q = q.where(PackFactRow.app == app_id)
    out: dict[str, list[dict]] = {}
    for row in session.scalars(q).all():
        try:
            value = int(row.value)
        except ValueError:
            continue
        out.setdefault(row.app, []).append(
            {
                "key": row.key,
                "label": COUNT_LABELS.get(row.key, row.key.replace("_", " ").capitalize()),
                "value": value,
                "updated_at": row.updated_at.isoformat().replace("+00:00", "Z") if row.updated_at else None,
            }
        )
    for items in out.values():
        items.sort(key=lambda c: c["key"])
    return out


@router.get("")
@cached_view(15.0)
def list_apps(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    inv = store.current
    states = request_states(request, datetime.now(timezone.utc))

    counts = app_counts(session)
    items = []
    for app_id, app_file in inv.apps.items():
        h = app_status(app_id, states, inv)
        items.append(
            {
                "app": app_id,
                "name": app_file.name,
                "owner_group": app_file.owner_group,
                "status": h.status,
                "components": len(app_file.components),
                "counts": counts.get(app_id, []),
            }
        )
    items.sort(key=lambda x: (-SEVERITY_ORDER[x["status"]], x["app"]))
    return {"apps": items}


@router.get("/{app_id}")
def get_app(
    app_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    inv = store.current
    app_file = inv.apps.get(app_id)
    if app_file is None:
        raise HTTPException(status_code=404, detail="App not found")

    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=1)
    pack_signals = pack_for(app_file.pack or app_id).signals(app_file)
    signal_map = pack_signals if pack_signals else {k: tpl % app_id for k, tpl in _GENERIC_SIGNALS.items()}
    scope = request_scope(request)
    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)
    from sentinel.stores.fanout import gather

    calls: dict = {"states": lambda: request_states(request, now)}
    for key, expr in signal_map.items():
        calls[f"sig:{key}"] = (lambda q=expr: scoped_range(metrics, q, start, now, 60, scope))
    res = gather(calls, timeout_s=timeout_s)

    states = {} if isinstance(res["states"], StoreUnavailable) else res["states"]
    health = app_status(app_id, states, inv)

    golden: dict[str, list] = {}
    for key in signal_map:
        val = res[f"sig:{key}"]
        if isinstance(val, StoreUnavailable):
            golden[key] = []
        else:
            golden[key] = [
                [int(pt[0].timestamp()), pt[1]]
                for s in val[:1]
                for pt in s.points
            ]

    comps = []
    for comp in app_file.components:
        cid = f"{app_id}/{comp.id}"
        st = states.get(cid)
        status = st.status if st else "no_data"
        comps.append(
            {
                "id": cid,
                "name": comp.name,
                "kind": comp.kind,
                "owner_group": comp.owner_group,
                "hosts": comp.hosts,
                "status": status,
                "reason": st.reason if st else None,
                "down_kind": st.down_kind if st else None,
            }
        )
    comps.sort(key=lambda c: (-SEVERITY_ORDER[c["status"]], c["id"]))

    return {
        "app": app_id,
        "name": app_file.name,
        "pack": app_file.pack or app_id,
        "owner_group": app_file.owner_group,
        "status": health.status,
        "counts": app_counts(session, app_id).get(app_id, []),
        "golden_signals": golden,
        "components": comps,
        "recent_logs": [],
        "open_alerts": [],
    }


@router.get("/{app_id}/key")
def get_app_key_signals(
    app_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    from sentinel.health.groups import evaluate_group_health
    from sentinel.stores.fanout import gather
    from sentinel.stores.logs import LogQuery, LogStore
    from sentinel.switches import switches_for_request

    inv = request.app.state.inventory_store.current
    app_file = inv.apps.get(app_id)
    if app_file is None:
        raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")

    sw = switches_for_request(request)
    pack = pack_for(app_file.pack or app_id)
    metrics: MetricsClient = request.app.state.metrics
    log_store: LogStore | None = getattr(request.app.state, "log_store", None)
    now = datetime.now(timezone.utc)
    start_24h = now - timedelta(hours=24)
    cutoff_15m = now - timedelta(minutes=15)
    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)

    scope = request_scope(request)
    active_signals = [sig for sig in pack.key_signals(app_file) if sw.is_on("signal", f"{app_id}/{sig.id}")]
    patterns = [p for p in pack.log_patterns(app_file) if sw.is_on("log_pattern", f"{app_id}/{p.id}")]
    active_groups = [grp for grp in app_file.node_groups if sw.is_on("group", f"{app_id}/{grp.id}")]

    calls: dict = {}
    for sig in active_signals:
        calls[f"inst:{sig.id}"] = (lambda q=sig.promql: scoped_instant(metrics, q, scope))
        calls[f"range:{sig.id}"] = (lambda q=sig.promql: scoped_range(metrics, q, start_24h, now, 3600, scope))
    if patterns and log_store is not None:
        pat_map = {p.id: p.match for p in patterns}
        lq = LogQuery(start=start_24h, end=now, app=app_id, components=sorted(scope.components))
        calls["patterns"] = lambda: log_store.pattern_counts(lq, pat_map, cutoff_15m)
    if active_groups:
        calls["groups"] = lambda: metrics.instant(f'sentinel_group_members{{sentinel_app="{app_id}"}}')

    res = gather(calls, timeout_s=timeout_s)

    signals_out: list[dict] = []
    for sig in active_signals:
        val: float | None = None
        state = "no_data"
        sparkline: list[list[float]] = []
        inst = res[f"inst:{sig.id}"]
        if not isinstance(inst, StoreUnavailable) and inst:
            val = float(inst[0].value)
            state = "healthy"
            if sig.direction == "lower_is_worse":
                if sig.crit is not None and val < sig.crit:
                    state = "critical"
                elif sig.warn is not None and val < sig.warn:
                    state = "warning"
            else:
                if sig.crit is not None and val > sig.crit:
                    state = "critical"
                elif sig.warn is not None and val > sig.warn:
                    state = "warning"
        series = res[f"range:{sig.id}"]
        if not isinstance(series, StoreUnavailable) and series:
            sparkline = [[int(pt[0].timestamp()), pt[1]] for pt in series[0].points]
        signals_out.append(
            {
                "id": sig.id,
                "title": sig.title,
                "unit": sig.unit,
                "pinned": sig.pinned,
                "value": val,
                "state": state,
                "warn": sig.warn,
                "crit": sig.crit,
                "sparkline": sparkline,
            }
        )

    pat_counts = res.get("patterns")
    if pat_counts is None or isinstance(pat_counts, StoreUnavailable):
        pat_counts = {}

    patterns_out: list[dict] = []
    for pat in patterns:
        pc = pat_counts.get(pat.id)
        patterns_out.append(
            {
                "id": pat.id,
                "title": pat.title,
                "match": pat.match,
                "severity": pat.severity,
                "min_count_5m": pat.min_count_5m,
                "hint": pat.hint,
                "count_15m": pc.count_15m if pc else 0,
                "count_24h": pc.count_24h if pc else 0,
                "first_seen": pc.first_seen.isoformat() if pc and pc.first_seen else None,
                "last_seen": pc.last_seen.isoformat() if pc and pc.last_seen else None,
            }
        )

    online_by_group: dict[str, int] = {}
    grp_res = res.get("groups")
    if grp_res is not None and not isinstance(grp_res, StoreUnavailable):
        for s in grp_res:
            gid = s.labels.get("group")
            if gid and s.labels.get("state") in ("online", "busy", "idle"):
                online_by_group[gid] = online_by_group.get(gid, 0) + int(s.value)

    groups_out: list[dict] = []
    for grp in active_groups:
        online = online_by_group.get(grp.id)
        gh = evaluate_group_health(grp.expected_count, online, grp.warn_below_pct, grp.crit_below_pct)
        groups_out.append(
            {
                "id": grp.id,
                "name": grp.name,
                "role": grp.role,
                "expected": grp.expected_count,
                "online": online,
                "status": gh.status,
                "note": gh.note,
            }
        )

    return {
        "app": app_id,
        "signals": signals_out,
        "log_patterns": patterns_out,
        "node_groups": groups_out,
    }


@router.get("/{app_id}/groups/{group_id}")
def get_app_group(
    app_id: str,
    group_id: str,
    request: Request,
    state: str | None = None,
    limit: int = 50,
    offset: int = 0,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    from sentinel.health.groups import GroupHealth, evaluate_group_health

    inv = request.app.state.inventory_store.current
    app_file = inv.apps.get(app_id)
    if app_file is None:
        raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")
    group = next((g for g in app_file.node_groups if g.id == group_id), None)
    if group is None:
        raise HTTPException(status_code=404, detail=f"Group '{group_id}' not found")

    metrics: MetricsClient = request.app.state.metrics
    online: int | None = None
    try:
        samples = metrics.instant(f'sentinel_group_members{{sentinel_app="{app_id}",group="{group_id}"}}')
        if samples:
            online = sum(
                int(s.value)
                for s in samples
                if s.labels.get("state") in ("online", "busy", "idle")
            )
    except StoreUnavailable:
        pass

    health = evaluate_group_health(
        group.expected_count,
        online,
        warn_below_pct=group.warn_below_pct,
        crit_below_pct=group.crit_below_pct,
    )
    from sentinel.health.rollup import off_reason
    from sentinel.switches import switches_for_request

    sw = switches_for_request(request)
    gkey = f"{app_id}/{group_id}"
    if not app_file.enabled or not group.enabled or not sw.is_on("group", gkey):
        reason = off_reason(sw, "app", app_id) if (not app_file.enabled or not sw.is_on("app", app_id)) else off_reason(sw, "group", gkey)
        health = GroupHealth(status="disabled", expected=group.expected_count, online=online, reason=reason)
    members: list[dict] = [{"name": h, "state": "unknown", "labels": {}} for h in group.hosts]
    if state:
        members = [m for m in members if m["state"] == state]
    total = len(members)
    paged = members[offset : offset + limit]

    return {
        "app": app_id,
        "group": group_id,
        "name": group.name,
        "role": group.role,
        "expected": group.expected_count,
        "online": online,
        "status": health.status,
        "reason": health.reason,
        "note": health.note,
        "total": total,
        "limit": limit,
        "offset": offset,
        "members": paged,
    }


@router.get("/{app_id}/components/{comp_id}")
def get_component_detail(
    app_id: str,
    comp_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    """Detailed metrics, time-series, and host links for a single component."""
    store: InventoryStore = request.app.state.inventory_store
    app_file = store.current.apps.get(app_id)
    if app_file is None:
        raise HTTPException(status_code=404, detail="App not found")
    full_id = f"{app_id}/{comp_id}"
    comp = next((c for c in app_file.components if c.id == full_id or c.id == comp_id), None)
    if comp is None:
        raise HTTPException(status_code=404, detail="Component not found")

    now = datetime.now(timezone.utc)
    states = request_states(request, now)
    status = states.get(comp.id, "unknown") if app_file.enabled else "disabled"
    hosts = list(getattr(comp, "hosts", []) or [])

    metrics_client: MetricsClient = request.app.state.metrics
    scope = request_scope(request)
    metric_cards: list[dict] = []
    series_out: list[dict] = []

    kind_metric = {
        "url": ("url_response_ms", "ms", "Response latency"),
        "avi_vs": ("avi_vs_response_ms", "ms", "VIP response"),
        "nas_share": ("nas_used_pct", "%", "NAS used"),
        "database": ("postgresql_backends", "", "Active backends"),
        "server": ("cpu_used_pct", "%", "CPU utilization"),
    }
    primary_metric, unit, title = kind_metric.get(comp.kind, ("cpu_used_pct", "%", "Utilization"))

    try:
        by_name = metrics_client.instant_by_name([
            "up",
            "cpu_used_pct",
            "mem_used_pct",
            "disk_used_pct",
            "url_response_ms",
            "avi_vs_response_ms",
            "nas_used_pct",
            "postgresql_backends",
        ])
        comp_samples = [
            s
            for s in by_name.get(primary_metric, [])
            if s.labels.get("sentinel_component") == comp.id
            or s.labels.get("host") in hosts
            or s.labels.get("sentinel_app") == app_id
        ]
        if comp_samples:
            avg_val = round(sum(s.value for s in comp_samples) / len(comp_samples), 1)
            metric_cards.append({"label": title, "value": f"{avg_val}{unit}"})
        if hosts:
            host_cpus = [round(s.value, 1) for s in by_name.get("cpu_used_pct", []) if s.labels.get("host") in hosts]
            host_mems = [round(s.value, 1) for s in by_name.get("mem_used_pct", []) if s.labels.get("host") in hosts]
            if host_cpus:
                metric_cards.append({"label": "Avg host CPU", "value": f"{round(sum(host_cpus) / len(host_cpus), 1)}%"})
            if host_mems:
                metric_cards.append({"label": "Avg host Mem", "value": f"{round(sum(host_mems) / len(host_mems), 1)}%"})

        now = datetime.now(timezone.utc)
        start = now - timedelta(hours=1)
        raw_series = scoped_range(metrics_client, primary_metric, start, now, 300, scope)
        filtered_series = [
            s
            for s in raw_series
            if s.labels.get("sentinel_component") == comp.id
            or s.labels.get("host") in hosts
            or s.labels.get("sentinel_app") == app_id
        ]
        for s in (filtered_series or raw_series)[:3]:
            lbl = s.labels.get("host") or s.labels.get("sentinel_component") or comp.id
            series_out.append({"label": lbl, "points": [[int(p[0].timestamp()), p[1]] for p in s.points]})
    except StoreUnavailable:
        pass

    return {
        "app": app_id,
        "app_name": app_file.name,
        "component": {
            "id": comp.id,
            "short_id": comp.id.split("/", 1)[-1],
            "name": getattr(comp, "name", comp.id),
            "kind": comp.kind,
            "status": status,
            "hosts": hosts,
        },
        "cards": metric_cards,
        "unit": unit,
        "chart_title": f"{title} (1h)",
        "timeseries": series_out,
    }
