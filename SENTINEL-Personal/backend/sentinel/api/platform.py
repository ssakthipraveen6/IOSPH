from dataclasses import asdict
from datetime import datetime, timezone
import threading
import time

from fastapi import APIRouter, Depends, Request

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.doctor import run as run_doctor
from sentinel.inventory.loader import InventoryStore
from sentinel.jobs.registry import default_jobs
from sentinel.stores.fanout import gather
from sentinel.stores.metrics import MetricsClient, StoreUnavailable, call_instant_by_name

router = APIRouter(tags=["platform"])

_PING_CACHE_LOCK = threading.Lock()
_PING_CACHE: dict[tuple[str, str], tuple[float, bool]] = {}
_PING_TTL_S = 30.0


def _node_up(url: str, path: str, auth: tuple[str, str] | None = None) -> bool:
    """Ask one store node directly whether it answers, so each site is reported on its own."""
    import httpx

    try:
        r = httpx.get(url.rstrip("/") + path, auth=auth, timeout=2.0)
        return r.status_code == 200
    except Exception:
        return False


def _node_up_cached(url: str, path: str, auth: tuple[str, str] | None = None) -> bool:
    key = (url.rstrip("/"), path)
    now = time.monotonic()
    with _PING_CACHE_LOCK:
        entry = _PING_CACHE.get(key)
        if entry is not None and (now - entry[0]) < _PING_TTL_S:
            return entry[1]
    up = _node_up(url, path, auth)
    with _PING_CACHE_LOCK:
        _PING_CACHE[key] = (time.monotonic(), up)
    return up


@router.get("/api/collectors")
def get_collectors(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    now = datetime.now(timezone.utc)

    reported: dict[str, tuple[datetime, str | None]] = {}
    try:
        for s in metrics.instant("up"):
            h = s.labels.get("host_name") or s.labels.get("host")
            if h:
                reported[h] = (s.at, s.labels.get("agent_version"))
    except StoreUnavailable:
        pass

    rows = []
    for app_id, app_file in store.current.apps.items():
        for comp in app_file.components:
            # Only servers run an agent; URL, Avi, NAS and database entries name endpoints, not hosts.
            if comp.kind != "server":
                continue
            for h in comp.hosts:
                if h not in reported:
                    rows.append(
                        {
                            "host": h,
                            "app": app_id,
                            "status": "no agent",
                            "version": None,
                            "lateness_s": None,
                        }
                    )
                else:
                    at, ver = reported[h]
                    lateness = max(0, int((now - at).total_seconds()))
                    rows.append(
                        {
                            "host": h,
                            "app": app_id,
                            "status": "silent" if lateness > 300 else "reporting",
                            "version": ver,
                            "lateness_s": lateness,
                        }
                    )
    return {"collectors": rows}


@router.get("/api/platform")
@cached_view(15.0)
def get_platform(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    metrics: MetricsClient = request.app.state.metrics
    settings = request.app.state.settings
    now_ts = datetime.now(timezone.utc).timestamp()
    vm_auth = getattr(metrics, "_auth", None)
    vm_urls = settings.victoria_nodes or [settings.victoria_url]
    ch_urls = settings.clickhouse_nodes or [settings.clickhouse_url]
    timeout_s = getattr(settings, "store_read_timeout_s", 15.0)

    platform_metrics = [
        "sentinel_job_last_run_seconds",
        "sentinel_job_failures_total",
        "sentinel_job_duration_seconds",
        "sentinel_job_overruns_total",
        "poller_breaker_open",
        "backup_ok",
    ]
    calls: dict = {"metrics": lambda: call_instant_by_name(metrics, platform_metrics)}
    for i, u in enumerate(vm_urls):
        calls[f"vm:{i}"] = (lambda url=u: _node_up_cached(url, "/health", vm_auth))
    for i, u in enumerate(ch_urls):
        calls[f"ch:{i}"] = (lambda url=u: _node_up_cached(url, "/ping"))

    res = gather(calls, timeout_s=timeout_s)

    last_runs: dict[str, float] = {}
    failures: dict[str, int] = {}
    durations: dict[str, float] = {}
    overruns: dict[str, int] = {}
    breakers = []
    backups = []
    vm_up = not isinstance(res["metrics"], StoreUnavailable)
    if vm_up:
        by_name = res["metrics"]
        for s in by_name.get("sentinel_job_last_run_seconds", []):
            j = s.labels.get("job")
            if j:
                last_runs[j] = s.value
        for s in by_name.get("sentinel_job_failures_total", []):
            j = s.labels.get("job")
            if j:
                failures[j] = int(s.value)
        for s in by_name.get("sentinel_job_duration_seconds", []):
            j = s.labels.get("job")
            if j:
                durations[j] = s.value
        for s in by_name.get("sentinel_job_overruns_total", []):
            j = s.labels.get("job")
            if j:
                overruns[j] = int(s.value)
        for s in by_name.get("poller_breaker_open", []):
            if s.value >= 1.0:
                breakers.append({"kind": s.labels.get("kind", ""), "target": s.labels.get("target", "")})
        for s in by_name.get("backup_ok", []):
            backups.append({"target": s.labels.get("target", s.labels.get("sentinel_component", "")), "ok": s.value == 1.0})

    jobs = []
    for job in default_jobs():
        lr = last_runs.get(job.name)
        if lr is None:
            state = "not_run"
        elif (now_ts - lr) > 3 * job.every_s:
            state = "critical"
        elif failures.get(job.name, 0) > 0:
            state = "failed"
        else:
            state = "ok"
        jobs.append(
            {
                "job": job.name,
                "every_s": job.every_s,
                "last_run": lr,
                "failures": failures.get(job.name, 0),
                "duration_s": durations.get(job.name),
                "timeout_s": job.timeout_s,
                "overruns": overruns.get(job.name, 0),
                "state": state,
            }
        )

    postgres_up = False
    try:
        from sqlalchemy import text

        with request.app.state.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        postgres_up = True
    except Exception:
        postgres_up = False

    return {
        "victoria_nodes": [
            {"url": u, "up": bool(res[f"vm:{i}"]) if not isinstance(res[f"vm:{i}"], StoreUnavailable) else False}
            for i, u in enumerate(vm_urls)
        ],
        "clickhouse_nodes": [
            {"url": u, "up": bool(res[f"ch:{i}"]) if not isinstance(res[f"ch:{i}"], StoreUnavailable) else False}
            for i, u in enumerate(ch_urls)
        ],
        "metrics_query_ok": vm_up,
        "postgres_up": postgres_up,
        "jobs": jobs,
        "breakers": breakers,
        "backups": backups,
        "api_requests_total": sum(request.app.state.api_metrics.requests_total.values())
        if hasattr(request.app.state, "api_metrics")
        else 0,
    }


@router.get("/api/platform/doctor")
def get_doctor(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.admin)),
) -> dict:
    cached = getattr(request.app.state, "doctor_results", None)
    if cached is None:
        checks = run_doctor(request.app.state.settings, request.app.state.inventory_store.current)
        cached = [asdict(c) for c in checks]
        request.app.state.doctor_results = cached
    return {"checks": cached}
