from datetime import datetime, timedelta, timezone
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.envscope import current_env, request_scopes
from sentinel.health.host_pct import FS_UTIL as HOST_FS_UTIL, HOST_CPU_BUSY_QUERY, HOST_UP_QUERY
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import ChangeRow
from sentinel.stores.fanout import gather
from sentinel.stores.logs import LogQuery
from sentinel.stores.metrics import MetricsClient, StoreUnavailable

router = APIRouter(prefix="/api/hosts", tags=["hosts"])

# The gateway writes OTLP metrics through Prometheus remote write, which adds unit suffixes
# (system.cpu.utilization -> system_cpu_utilization_ratio). Accept both spellings.
CPU_UTIL = '{__name__=~"system_cpu_utilization(_ratio)?"}'
MEM_UTIL = '{__name__=~"system_memory_utilization(_ratio)?"}'
NET_IO = '{__name__=~"system_network_io(_bytes_total)?"}'


def _pct(value: float) -> float:
    """OpenTelemetry utilization metrics are ratios (0 to 1); screens show percent.

    Values above 1 are taken as percent already (older collectors and tests send percent).
    """
    return value * 100.0 if value <= 1.0 else value


def _host_of(labels: dict) -> str | None:
    return labels.get("host_name") or labels.get("host")


def cpu_busy_by_host_and_core(samples: list) -> dict[str, dict[str, float]]:
    """Busy percent per host and core. With a ``state`` label, busy = every state except idle."""
    out: dict[str, dict[str, float]] = {}
    for s in samples:
        host = _host_of(s.labels)
        if not host:
            continue
        state = s.labels.get("state")
        if state == "idle":
            continue
        core = s.labels.get("cpu", "all")
        cores = out.setdefault(host, {})
        cores[core] = cores.get(core, 0.0) + _pct(s.value)
    return {h: {c: round(min(100.0, v), 1) for c, v in cores.items()} for h, cores in out.items()}


def mem_used_by_host(samples: list) -> dict[str, float]:
    """Used memory percent per host (the ``used`` state when the metric is split by state)."""
    out: dict[str, float] = {}
    for s in samples:
        host = _host_of(s.labels)
        state = s.labels.get("state")
        if host and (state is None or state == "used"):
            out[host] = round(_pct(s.value), 1)
    return out



@cached_view(15.0, ignore_query=True)
def _all_host_rows(request: Request, _user: SessionUser) -> list[dict]:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics

    inv_hosts: dict[str, dict] = {}
    for app_id, app_file in store.current.apps.items():
        for comp in app_file.components:
            if comp.kind != "server":
                continue
            for h in comp.hosts:
                inv_hosts[h] = {
                    "host": h,
                    "app": app_id,
                    "component": f"{app_id}/{comp.id}",
                    "pool": comp.id,
                    "os": store.current.host_os.get(h),
                    "os_version": None,
                    "site": "primary",
                    "status": "no_data",
                    "cpu_pct": None,
                    "mem_pct": None,
                    "worst_disk_pct": None,
                    "agent_version": None,
                    "last_seen": None,
                    "not_in_inventory": False,
                }
        for ng in app_file.node_groups:
            if not ng.enabled:
                continue
            for h in ng.hosts:
                if h not in inv_hosts:
                    inv_hosts[h] = {
                        "host": h,
                        "app": app_id,
                        "component": f"{app_id}/{ng.id}",
                        "pool": ng.name or ng.id,
                        "os": ng.os or store.current.host_os.get(h),
                        "os_version": None,
                        "site": "primary",
                        "status": "no_data",
                        "cpu_pct": None,
                        "mem_pct": None,
                        "worst_disk_pct": None,
                        "agent_version": None,
                        "last_seen": None,
                        "not_in_inventory": False,
                    }

    scope, everything = request_scopes(request)
    env_now = current_env.get()
    default_env = getattr(store, "default_env", None)
    from sentinel.stores.fanout import gather

    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)
    res = gather(
        {
            "up": lambda: metrics.instant(HOST_UP_QUERY),
            "cpu": lambda: metrics.instant(HOST_CPU_BUSY_QUERY),
            "mem": lambda: metrics.instant('max by (host_name, host) ({__name__=~"system_memory_utilization(_ratio)?",state="used"})'),
            "disk": lambda: metrics.instant(f"max by (host_name, host) ({HOST_FS_UTIL})"),
        },
        timeout_s=timeout_s,
    )
    if not isinstance(res["up"], StoreUnavailable):
        for s in res["up"]:
            h = _host_of(s.labels)
            if not h:
                continue
            if h not in inv_hosts:
                # A host that reports but is not a server in this environment's inventory.
                if everything.has_host(h) and not scope.has_host(h):
                    continue  # it belongs to the other environment
                reported_env = s.labels.get("sentinel_env") or default_env
                if env_now is not None and reported_env and reported_env != env_now:
                    continue
                inv_hosts[h] = {
                    "host": h,
                    "app": None,
                    "component": None,
                    "pool": None,
                    "os": s.labels.get("os"),
                    "os_version": s.labels.get("os_version"),
                    "site": s.labels.get("sentinel_site", "primary"),
                    "status": "healthy" if s.value == 1.0 else "critical",
                    "cpu_pct": None,
                    "mem_pct": None,
                    "worst_disk_pct": None,
                    "agent_version": s.labels.get("agent_version"),
                    "last_seen": s.at.isoformat().replace("+00:00", "Z"),
                    "not_in_inventory": True,
                }
            else:
                inv_hosts[h]["status"] = "healthy" if s.value == 1.0 else "critical"
                inv_hosts[h]["last_seen"] = s.at.isoformat().replace("+00:00", "Z")
    if not isinstance(res["cpu"], StoreUnavailable):
        for s in res["cpu"]:
            h = _host_of(s.labels)
            if h in inv_hosts:
                inv_hosts[h]["cpu_pct"] = round(max(0.0, min(100.0, float(s.value))), 1)
    if not isinstance(res["mem"], StoreUnavailable):
        for s in res["mem"]:
            h = _host_of(s.labels)
            if h in inv_hosts:
                inv_hosts[h]["mem_pct"] = round(_pct(float(s.value)), 1)
    if not isinstance(res["disk"], StoreUnavailable):
        for s in res["disk"]:
            h = _host_of(s.labels)
            if h in inv_hosts:
                cur = inv_hosts[h]["worst_disk_pct"]
                inv_hosts[h]["worst_disk_pct"] = round(max(cur or 0.0, _pct(float(s.value))), 1)

    return list(inv_hosts.values())


@router.get("")
def list_hosts(
    request: Request,
    app: str | None = None,
    os: str | None = None,
    site: str | None = None,
    status: str | None = None,
    limit: int | None = Query(default=None, ge=1, le=500),
    cursor: int = Query(default=0, ge=0),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    all_rows = _all_host_rows(request, _user)

    rows = all_rows
    if app:
        rows = [r for r in rows if r["app"] == app]
    if os:
        rows = [r for r in rows if r["os"] == os]
    if site:
        rows = [r for r in rows if r["site"] == site]
    if status:
        rows = [r for r in rows if r["status"] == status]

    total = len(rows)
    if limit is not None:
        page = rows[cursor : cursor + limit]
        next_cursor = cursor + limit if (cursor + limit) < total else None
        return {"hosts": page, "total": total, "next_cursor": next_cursor}

    return {"hosts": rows}


@router.get("/{host}/processes")
def get_host_processes(
    host: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    """Per-process CPU, RSS memory, threads, and open files/handles with 1h sparkline."""
    metrics: MetricsClient = request.app.state.metrics
    safe = host.replace("\\", "").replace('"', "")
    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=1)
    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)

    queries = {
        "cpu": f'sum by (process_executable_name, process_owner) (rate(process_cpu_time_seconds_total{{host_name="{safe}"}}[5m])) * 100',
        "rss": f'max by (process_executable_name, process_owner) (process_memory_usage{{host_name="{safe}"}})',
        "threads": f'max by (process_executable_name, process_owner) (process_threads{{host_name="{safe}"}})',
        "fds": f'max by (process_executable_name, process_owner) (process_open_file_descriptors{{host_name="{safe}"}} or process_handles{{host_name="{safe}"}})',
    }
    res = gather(
        {
            **{k: (lambda q=q: metrics.instant(q)) for k, q in queries.items()},
            "cpu_range": (lambda: metrics.range(queries["cpu"], start, now, 300)),
        },
        timeout_s=timeout_s,
    )
    degraded = any(isinstance(v, StoreUnavailable) for v in res.values())
    procs: dict[str, dict] = {}

    def _pname(labels: dict[str, str]) -> str:
        return labels.get("process_executable_name") or labels.get("process") or "unknown"

    for metric_key, field_name in (("cpu", "cpu_pct"), ("rss", "rss_bytes"), ("threads", "threads"), ("fds", "open_files")):
        val = res[metric_key]
        if isinstance(val, StoreUnavailable):
            continue
        for s in val:
            name = _pname(s.labels)
            row = procs.setdefault(
                name,
                {
                    "name": name,
                    "owner": s.labels.get("process_owner", ""),
                    "cpu_pct": None,
                    "rss_bytes": None,
                    "threads": None,
                    "open_files": None,
                    "sparkline": [],
                },
            )
            row[field_name] = round(float(s.value), 2)

    cpu_rng = res["cpu_range"]
    if not isinstance(cpu_rng, StoreUnavailable):
        for ser in cpu_rng:
            name = _pname(ser.labels)
            if name in procs:
                procs[name]["sparkline"] = [[int(t.timestamp()), round(v, 2)] for t, v in ser.points]

    rows = sorted(procs.values(), key=lambda r: (-(r["cpu_pct"] or 0.0), -(r["rss_bytes"] or 0.0), r["name"]))
    return {"host": host, "processes": rows, "degraded": degraded}


@router.get("/{host}")
def get_host(
    host: str,
    request: Request,
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    log_store = request.app.state.log_store
    now = datetime.now(timezone.utc)

    scope, everything = request_scopes(request)
    in_inventory = scope.has_host(host)
    if not in_inventory and everything.has_host(host):
        raise HTTPException(
            status_code=404,
            detail=f"Host {host} belongs to the other environment; switch PROD/STG in the header to see it",
        )
    if not in_inventory:
        # Hosts found by group discovery are not in the YAML, but they do report metrics.
        safe = host.replace("\\", "").replace('"', "")
        try:
            seen = metrics.instant(f'count({{host_name="{safe}"}}) or count({{host="{safe}"}})')
        except StoreUnavailable:
            seen = [None]  # cannot tell while the store is down, so show the page
        if not seen:
            raise HTTPException(status_code=404, detail=f"Host {host} is not in the inventory and reports no metrics")

    fix_actions: list[dict] = []
    can_run = user.role in (Role.operator, Role.manager, Role.admin)
    for app_file in store.current.apps.values():
        for comp in app_file.components:
            if host in comp.hosts:
                for fa_id in comp.fix_actions:
                    fa = next((f for f in app_file.fix_actions if f.id == fa_id), None)
                    if fa:
                        fix_actions.append(
                            {
                                "id": fa.id,
                                "title": fa.title,
                                "disabled": not can_run,
                                "component_id": f"{app_file.app}/{comp.id}",
                            }
                        )

    safe_host = host.replace("\\", "").replace('"', "")
    hsel = f'host_name="{safe_host}"'
    # The host page's store calls are independent, so they run at the same time; one slow or
    # failed query only blanks its own panel. Disks use the same pseudo/read-only file system
    # filter as health rules and Capacity (tmpfs, squashfs, ISO mounts are always "full").
    got = gather(
        {
            "cores": lambda: metrics.instant(CPU_UTIL.replace("}", f",{hsel}}}")),
            "overall": lambda: metrics.instant(f"max(cpu_used_pct{{{hsel}}})"),
            "mem": lambda: metrics.instant(MEM_UTIL.replace("}", f",{hsel}}}")),
            "disks": lambda: metrics.instant(HOST_FS_UTIL.replace("}", f",{hsel}}}")),
            "net": lambda: metrics.instant(f"sum(rate({NET_IO.replace('}', f',{hsel}}}')}[5m]))"),
            "logs": lambda: list(
                log_store.search(LogQuery(start=now - timedelta(hours=1), end=now, host=host, limit=50))
            ),
        }
    )

    def ok(key: str):
        value = got.get(key)
        return None if value is None or isinstance(value, StoreUnavailable) else value

    cpu_per_core: list[dict] | None = []
    cpu_pct: float | None = None
    memory: dict = {}
    disks: list[dict] = []
    network: dict = {}
    core_samples = ok("cores")
    if core_samples is not None:
        cores = cpu_busy_by_host_and_core(core_samples).get(host, {})
        if list(cores.keys()) == ["all"]:
            cpu_per_core = None
            overall = ok("overall")
            cpu_pct = round(float(overall[0].value), 1) if overall else cores["all"]
        else:
            cpu_per_core = [
                {"cpu": c, "core": c, "pct": v}
                for c, v in sorted(cores.items(), key=lambda kv: (len(kv[0]), kv[0]))
            ]
            cpu_pct = round(sum(cores.values()) / len(cores), 1) if cores else None
    mem_samples = ok("mem")
    if mem_samples is not None:
        used = mem_used_by_host(mem_samples).get(host)
        if used is not None:
            memory = {"used_pct": used}
    for s in ok("disks") or []:
        disks.append({"mount": s.labels.get("mountpoint", "/"), "used_pct": round(_pct(s.value), 1)})
    net_samples = ok("net")
    if net_samples:
        network = {"bytes_per_sec": round(net_samples[0].value, 1)}

    logs: list[dict] = [
        {
            "at": line.at.isoformat().replace("+00:00", "Z"),
            "level": line.level,
            "message": line.message,
        }
        for line in ok("logs") or []
    ]

    host_cis = {
        ci
        for app_file in store.current.apps.values()
        for ci in [app_file.snow_ci if host in [h for c in app_file.components for h in c.hosts] else None]
        + [c.snow_ci for c in app_file.components if host in c.hosts]
        + [g.snow_ci for g in app_file.node_groups if host in g.hosts]
        if ci
    }
    changes = [
        {"number": c.number, "ci": c.ci, "short_description": c.short_description, "state": c.state}
        for c in session.scalars(
            select(ChangeRow)
            .where(ChangeRow.ci.in_(host_cis))
            .order_by(ChangeRow.planned_start.desc())
            .limit(20)
        ).all()
    ] if host_cis else []

    return {
        "host": host,
        "os": store.current.host_os.get(host),
        "cpu_pct": cpu_pct,
        "cpu_per_core": cpu_per_core,
        "memory": memory,
        "disks": disks,
        "network": network,
        "top_processes": [],
        "services_down": [],
        "jvm": None,
        "logs": logs,
        "changes": changes,
        "fix_actions": fix_actions,
    }
