"""Infrastructure health overview endpoint (Linux, Windows, DBs, K8s, Avi VIPs, NAS)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.api.hosts import _all_host_rows
from sentinel.envscope import current_env, request_scope, sample_in_scope, scoped_range
from sentinel.stores.metrics import StoreUnavailable

router = APIRouter(prefix="/api/infra", tags=["infra"])


def app_id_for_pack(inv, pack: str) -> str | None:
    """First app in the (env-filtered) inventory that uses ``pack``, so screens don't hard-code app ids."""
    return next((a for a, f in sorted(inv.apps.items()) if (f.pack or a) == pack), None)


def _avg(vals: list[float]) -> float | None:
    return round(sum(vals) / len(vals), 1) if vals else None


@router.get("/overview")
@cached_view(10.0)
def infra_overview(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    env = current_env.get()
    inv = request.app.state.inventory_store.current
    scope = request_scope(request)
    metrics = request.app.state.metrics
    scope = request_scope(request)

    by_name: dict[str, list] = {}
    unavailable = False
    try:
        # Not env-filtered: kube-state-metrics, Avi and NAS series carry no host or component label.
        by_name = metrics.instant_by_name(
            [
                "postgresql_backends",
                "postgresql_cache_hit_ratio",
                "kube_pod_status_phase",
                "avi_vs_up",
                "avi_vs_response_ms",
                "nas_share_up",
                "nas_used_pct",
            ],
        )
    except StoreUnavailable:
        unavailable = True

    # Same rows and metrics as the Hosts page, so both pages always agree. __wrapped__ skips
    # _all_host_rows' own cache: it keys on the URL path, which is this cached view's key too,
    # so calling the cached version here would wait on itself.
    host_rows = []
    os_buckets: dict[str, list[dict]] = {"linux": [], "windows": []}
    for r in _all_host_rows.__wrapped__(request, _user):
        os_kind = "windows" if "win" in (r["os"] or "").lower() else "linux"
        cpu, mem, disk = r["cpu_pct"], r["mem_pct"], r["worst_disk_pct"]
        is_up = None if r["status"] == "no_data" else r["status"] != "critical"
        status = "unknown"
        if is_up is not None:
            if not is_up or (cpu is not None and cpu >= 85) or (disk is not None and disk >= 90):
                status = "critical"
            elif (cpu is not None and cpu >= 75) or (mem is not None and mem >= 85) or (disk is not None and disk >= 80):
                status = "warning"
            else:
                status = "healthy"
        row = {"host": r["host"], "os": os_kind, "up": is_up, "cpu_pct": cpu, "mem_pct": mem, "disk_pct": disk, "status": status}
        host_rows.append(row)
        os_buckets[os_kind].append(row)

    def _os_summary(rows: list[dict]) -> dict:
        return {
            "total": len(rows),
            "up": sum(1 for r in rows if r["up"] is True),
            "avg_cpu_pct": _avg([r["cpu_pct"] for r in rows if r["cpu_pct"] is not None]),
            "avg_mem_pct": _avg([r["mem_pct"] for r in rows if r["mem_pct"] is not None]),
            "avg_disk_pct": _avg([r["disk_pct"] for r in rows if r["disk_pct"] is not None]),
        }

    db_comps = [c for c in inv.components.values() if getattr(c, "kind", None) == "database"]
    db_backends = [s.value for s in by_name.get("postgresql_backends", [])]
    db_cache = [s.value for s in by_name.get("postgresql_cache_hit_ratio", [])]

    k8s_running = sum(
        1
        for s in by_name.get("kube_pod_status_phase", [])
        if s.labels.get("phase", "").lower() == "running" and s.value > 0
    )
    k8s_other = sum(
        1
        for s in by_name.get("kube_pod_status_phase", [])
        if s.labels.get("phase", "").lower() != "running" and s.value > 0
    )

    avi_samples = by_name.get("avi_vs_up", [])
    avi_resp = [s.value for s in by_name.get("avi_vs_response_ms", [])]
    nas_samples = by_name.get("nas_share_up", [])
    nas_used = [s.value for s in by_name.get("nas_used_pct", [])]

    cpu_series: list[dict] = []
    mem_series: list[dict] = []
    if not unavailable:
        now = datetime.now(timezone.utc)
        start = now - timedelta(hours=1)
        # Idle fraction per host: the utilization gauge, else idle seconds over all CPU seconds
        # (collector 0.160 sends CPU time without a per-core label, so a plain idle rate is
        # the number of idle cores, not a fraction).
        util_idle = 'avg by (host_name) ({__name__=~"system_cpu_utilization(_ratio)?",state="idle"})'
        t = '{__name__=~"system_cpu_time(_seconds_total)?"'
        time_idle = f'sum by (host_name) (rate({t},state="idle"}}[5m])) / sum by (host_name) (rate({t}}}[5m]))'
        mem = '{__name__=~"system_memory_utilization(_ratio)?",state="used"}'
        lines = [
            (cpu_series, "Average across hosts", f"100 * (1 - avg({util_idle}) or 1 - avg({time_idle}))"),
            (cpu_series, "Busiest host", f"100 * (1 - min({util_idle}) or 1 - min({time_idle}))"),
            (mem_series, "Average across hosts", f"avg({mem}) * 100"),
            (mem_series, "Fullest host", f"max({mem}) * 100"),
        ]
        try:
            for out, label, query in lines:
                for s in scoped_range(metrics, query, start, now, 300, scope)[:1]:
                    out.append({"label": label, "points": [[int(t.timestamp()), v] for t, v in s.points]})
        except StoreUnavailable:
            pass

    return {
        "env": env,
        "unavailable": unavailable,
        "linux": _os_summary(os_buckets["linux"]),
        "windows": _os_summary(os_buckets["windows"]),
        "databases": {
            "total": len(db_comps),
            "total_backends": int(sum(db_backends)) if db_backends else 0,
            "avg_cache_hit_ratio": _avg(db_cache),
        },
        "kubernetes": {
            "pods_running": k8s_running,
            "pods_non_running": k8s_other,
        },
        "avi_vips": {
            "total": len(avi_samples),
            "up": sum(1 for s in avi_samples if s.value > 0),
            "avg_response_ms": _avg(avi_resp),
        },
        "nas": {
            "total": len(nas_samples),
            "up": sum(1 for s in nas_samples if s.value > 0),
            "avg_used_pct": _avg(nas_used),
        },
        "hosts": host_rows,
        "timeseries": {
            "cpu": cpu_series,
            "memory": mem_series,
        },
    }


@router.get("/catalog")
@cached_view(15.0)
def infra_catalog(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    """Global no-dead-ends catalog of all apps, product packs, components, and hosts."""
    from sentinel.api.topology import request_states
    from sentinel.health.rollup import app_status

    inv = request.app.state.inventory_store.current
    scope = request_scope(request)
    states = request_states(request, datetime.now(timezone.utc))
    apps_out: list[dict] = []
    total_components = 0
    total_hosts: set[str] = set()

    for app_id, app_file in sorted(inv.apps.items()):
        if not scope.has_home_app(app_id):
            continue
        comps_out = []
        for comp in app_file.components:
            state = states.get(f"{app_id}/{comp.id}")  # states are keyed "app/component"
            st = (state.status if state else "no_data") if app_file.enabled else "disabled"
            hosts = list(getattr(comp, "hosts", []) or [])
            total_hosts.update(hosts)
            comps_out.append({
                "id": comp.id,
                "short_id": comp.id.split("/", 1)[-1],
                "name": getattr(comp, "name", comp.id),
                "kind": comp.kind,
                "status": st,
                "hosts": hosts,
            })
        total_components += len(comps_out)
        apps_out.append({
            "app": app_id,
            "name": app_file.name,
            "pack": getattr(app_file, "pack", None) or "generic",
            "owner_group": app_file.owner_group,
            "enabled": app_file.enabled,
            "status": app_status(app_id, states, inv).status,
            "components": comps_out,
        })

    return {
        "total_apps": len(apps_out),
        "total_components": total_components,
        "total_hosts": len(total_hosts),
        "apps": apps_out,
    }


@router.get("/console-overview")
@cached_view(15.0)
def infra_console_overview(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    """Platform overview matching Console overview (KPIs, delivery chain, grouped sparklines, region health)."""
    from sentinel.api.topology import request_states
    from sentinel.health.rollup import app_status

    env = current_env.get()
    inv = request.app.state.inventory_store.current
    scope = request_scope(request)
    scope = request_scope(request)
    metrics = request.app.state.metrics
    now = datetime.now(timezone.utc)
    states = request_states(request, now)

    by_name: dict[str, list] = {}
    unavailable = False
    try:
        raw = metrics.instant_by_name([
            "up",
            "url_response_ms",
            "jenkins_queue_length",
            "jenkins_busy_executors",
            "jenkins_build_failure_rate",
            "artifactory_storage_used_pct",
            "bitbucket_git_clone_duration_ms",
            "sonarqube_ce_queue_length",
            "github_api_latency_ms",
        ])
        # Keep only this environment's series (prod and staging may share app ids).
        by_name = {k: [s for s in v if sample_in_scope(s.labels, scope)] for k, v in raw.items()}
    except StoreUnavailable:
        unavailable = True

    up_samples = by_name.get("up", [])
    agents_online = sum(1 for s in up_samples if s.value > 0)
    agents_total = len(up_samples)
    queue_vals = [s.value for s in by_name.get("jenkins_queue_length", [])]
    queue_sum = int(sum(queue_vals)) if queue_vals else 0
    fail_vals = [s.value for s in by_name.get("jenkins_build_failure_rate", [])]
    deploy_ok_pct = round(max(0.0, 100.0 - (sum(fail_vals) / len(fail_vals))), 1) if fail_vals else None

    lat_by_app: dict[str, list[float]] = {}
    for s in by_name.get("url_response_ms", []):
        a = s.labels.get("sentinel_app")
        if a:
            lat_by_app.setdefault(a, []).append(s.value)

    # Trend sparklines from 1h range
    trend_by_app: dict[str, list[float]] = {}
    builds_series: list[float] = []
    wait_series: list[float] = []
    if not unavailable:
        start = now - timedelta(hours=1)
        try:
            for s in scoped_range(metrics, "url_response_ms", start, now, 300, scope):
                a = s.labels.get("sentinel_app")
                if a and a not in trend_by_app:
                    trend_by_app[a] = [round(p[1], 1) for p in s.points]
            for s in scoped_range(metrics, "jenkins_busy_executors", start, now, 300, scope)[:1]:
                builds_series = [round(p[1], 1) for p in s.points]
            for s in scoped_range(metrics, "jenkins_queue_oldest_seconds", start, now, 300, scope)[:1]:
                wait_series = [round(p[1] / 60.0, 2) for p in s.points]
        except StoreUnavailable:
            pass

    cat_titles = {
        "ci_cd": "CI / CD orchestration",
        "source_artifacts": "Source & artifacts",
        "security_quality": "Code quality & security",
        "platform": "Platform & AI tools",
    }
    grouped: dict[str, list[dict]] = {k: [] for k in cat_titles}
    region_counts: dict[str, dict[str, int]] = {}
    app_count = 0
    crit_apps = 0

    for app_id, app_file in sorted(inv.apps.items()):
        if not app_file.enabled or not scope.has_home_app(app_id):
            continue
        app_count += 1
        st = app_status(app_id, states, inv).status
        if st == "critical":
            crit_apps += 1
        cat = getattr(app_file, "category", None) or "platform"
        bucket = cat if cat in grouped else "platform"
        avg_ms = _avg(lat_by_app.get(app_id, []))
        grouped[bucket].append({
            "id": app_id,
            "name": app_file.name,
            "scope": getattr(app_file, "region", "global").upper(),
            "state": st,
            "metric": {
                "value": f"{avg_ms} ms" if avg_ms is not None else st.upper(),
                "label": "avg latency" if avg_ms is not None else "status",
            },
            "k1": {"label": "Components", "value": str(len(app_file.components))},
            "k2": {"label": "Owner", "value": app_file.owner_group},
            "trend": trend_by_app.get(app_id, []),
        })
        for reg in getattr(app_file, "regions", None) or [getattr(app_file, "region", "emea")]:
            rc = region_counts.setdefault(reg.upper(), {"healthy": 0, "warning": 0, "critical": 0})
            if st in rc:
                rc[st] += 1

    groups_out = [
        {"title": cat_titles[k], "apps": apps_list}
        for k, apps_list in grouped.items()
        if apps_list
    ]

    kpis = [
        {
            "label": "Active Apps",
            "value": str(app_count),
            "sublabel": f"{crit_apps} critical" if crit_apps else "All monitored",
            "tone": "crit" if crit_apps else "ok",
            "to": "/apps",
        },
        {
            "label": "CI Build Queue",
            "value": str(queue_sum),
            "sublabel": "Queued jobs" if not unavailable else "Metrics offline",
            "tone": "warn" if queue_sum > 10 else "ok",
            "to": f"/apps/{jenkins_app}" if (jenkins_app := app_id_for_pack(inv, "jenkins")) else "/apps",
        },
        {
            "label": "Agents Online",
            "value": f"{agents_online} / {agents_total}" if agents_total else "—",
            "sublabel": "Host collectors",
            "tone": "ok" if agents_total and agents_online == agents_total else "warn",
            "to": "/hosts",
        },
        {
            "label": "Deploy Success",
            "value": f"{deploy_ok_pct}%" if deploy_ok_pct is not None else "—",
            "sublabel": "24h build pass rate",
            "tone": "ok" if (deploy_ok_pct or 0) >= 95 else "warn",
            "to": "/slos",
        },
    ]

    chain = [
        {"name": "Bitbucket", "sub": "SCM", "p95": f"{_avg([s.value for s in by_name.get('bitbucket_git_clone_duration_ms', [])]) or '—'} ms"},
        {"name": "Jenkins", "sub": "CI/CD", "p95": f"{queue_sum} queued"},
        {"name": "SonarQube", "sub": "Quality", "p95": f"{int(sum(s.value for s in by_name.get('sonarqube_ce_queue_length', [])))} tasks"},
        {"name": "Artifactory", "sub": "Artifacts", "p95": f"{_avg([s.value for s in by_name.get('artifactory_storage_used_pct', [])]) or '—'}% used"},
        {"name": "GitHub / Edge", "sub": "Delivery", "p95": f"{_avg([s.value for s in by_name.get('github_api_latency_ms', [])]) or '—'} ms"},
    ]

    # A golden path in inventory/golden-path.yaml replaces the built-in chain, in its own order.
    chain_name = None
    if inv.golden_paths:
        from sentinel.api.golden_path import golden_path_payload

        first = golden_path_payload(inv, states)["paths"][0]
        chain_name = first["name"]
        chain = [
            {"name": st["name"], "sub": (st["category"] or "app").replace("_", " "), "p95": st["status"].replace("_", " "),
             "app": st["app"], "status": st["status"]}
            for st in first["steps"]
        ]

    return {
        "env": env,
        "unavailable": unavailable,
        "kpis": kpis,
        "chain": chain,
        "chain_name": chain_name,
        "groups": groups_out,
        "chart": {
            "builds": builds_series,
            "queue_wait_min": wait_series,
        },
        "region_health": [
            {"region": reg, **counts} for reg, counts in sorted(region_counts.items())
        ],
    }


@router.get("/geo/{app_id}")
@cached_view(15.0)
def infra_geo_replication(
    app_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    """Regional primary/mirror status and replication lag series for multi-region apps."""
    inv = request.app.state.inventory_store.current
    app_file = inv.apps.get(app_id)
    if app_file is None:
        return {"app": app_id, "regions": [], "lag_series": []}

    metrics = request.app.state.metrics
    scope = request_scope(request)
    pack = app_file.pack or app_id
    lag_metric = "bitbucket_mirror_sync_lag_seconds" if pack == "bitbucket" else "artifactory_replication_lag_seconds"
    lag_series: list[dict] = []
    storage_pct: float | None = None

    try:
        by_name = metrics.instant_by_name(["artifactory_storage_used_pct", lag_metric])
        st_vals = [
            s.value for s in by_name.get("artifactory_storage_used_pct", [])
            if s.labels.get("sentinel_app") == app_id and sample_in_scope(s.labels, scope)
        ]
        storage_pct = _avg(st_vals)
        now = datetime.now(timezone.utc)
        start = now - timedelta(hours=1)
        lag_all = scoped_range(metrics, lag_metric, start, now, 300, scope)
        # Prefer this app's series; fall back to unlabelled ones as before.
        lag_own = [s for s in lag_all if s.labels.get("sentinel_app") == app_id] or lag_all
        for s in lag_own[:3]:
            lbl = s.labels.get("region") or s.labels.get("sentinel_app") or app_id
            lag_series.append({"label": lbl, "points": [[int(p[0].timestamp()), round(p[1], 2)] for p in s.points]})
    except StoreUnavailable:
        pass

    regions = getattr(app_file, "regions", None) or ["emea", "apac", "amer"]
    reg_cards = []
    for idx, r in enumerate(regions):
        reg_cards.append({
            "region": r.upper(),
            "role": "Primary" if idx == 0 else "Mirror",
            "components": len(app_file.components),
            "storage_pct": storage_pct,
        })

    return {
        "app": app_id,
        "regions": reg_cards,
        "lag_series": lag_series,
    }
