from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request

from sentinel.api.cache import cached_view
from sentinel.envscope import request_scope, sample_in_scope
from sentinel.forecast import days_until_limit
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.inventory.loader import InventoryStore
from sentinel.stores.fanout import gather
from sentinel.stores.metrics import MetricsClient, Sample, StoreUnavailable, call_instant_by_name

router = APIRouter(prefix="/api/avi-nas", tags=["avi-nas"])


def _comp_id(sample: Sample, alt_label: str) -> str:
    return (
        sample.labels.get("component")
        or sample.labels.get("sentinel_component")
        or sample.labels.get(alt_label)
        or ""
    )


def _days_until_full(samples: list) -> float | None:
    pts: list[tuple[datetime, float]] = []
    for p in samples:
        if hasattr(p, "points"):
            pts.extend(p.points)
        else:
            pts.append((p.at, p.value))
    return days_until_limit(pts)

@router.get("")
@cached_view(15.0)
def get_avi_nas(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics

    avi_up: dict[str, bool] = {}
    pool_up: dict[str, int] = {}
    pool_total: dict[str, int] = {}
    p95_ms: dict[str, float] = {}
    local_ms_by_app: dict[str, float] = {}
    nas_up: dict[str, bool] = {}
    nas_pct: dict[str, float] = {}
    nas_latency: dict[str, float] = {}
    nas_series: dict[str, list[Sample]] = defaultdict(list)
    network_paths: list[dict] = []
    degraded = False

    scope = request_scope(request)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=7)
    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)
    metric_names = [
        "avi_vs_up",
        "avi_pool_members_up",
        "avi_pool_member_up",
        "avi_pool_members_total",
        "avi_vs_response_ms",
        "sentinel_probe_localhost_ms",
        "nas_share_up",
        "nas_used_pct",
        "sentinel_probe_nas_ms",
        "nas_latency_ms",
    ]
    res = gather(
        {
            "instant": lambda: call_instant_by_name(metrics, metric_names),
            "nas_range": lambda: metrics.range("nas_used_pct", start, end, 3600),
        },
        timeout_s=timeout_s,
    )

    inst = res["instant"]
    if isinstance(inst, StoreUnavailable):
        degraded = True
    else:
        for s in inst.get("avi_vs_up", []):
            cid = _comp_id(s, "vs")
            if cid:
                avi_up[cid] = s.value >= 1.0
        for metric_name in ("avi_pool_members_up", "avi_pool_member_up"):
            for s in inst.get(metric_name, []):
                cid = _comp_id(s, "vs")
                if cid and cid not in pool_up:
                    pool_up[cid] = int(round(s.value))
        for s in inst.get("avi_pool_members_total", []):
            cid = _comp_id(s, "vs")
            if cid:
                pool_total[cid] = int(round(s.value))
        for s in inst.get("avi_vs_response_ms", []):
            cid = _comp_id(s, "vs")
            if cid:
                p95_ms[cid] = round(float(s.value), 2)
        for s in inst.get("sentinel_probe_localhost_ms", []):
            if not sample_in_scope(s.labels, scope):
                continue
            app_name = s.labels.get("app") or s.labels.get("sentinel_app") or ""
            if app_name:
                local_ms_by_app[app_name] = float(s.value)
            network_paths.append(
                {
                    "app": app_name,
                    "host": s.labels.get("host", ""),
                    "localhost_ms": round(float(s.value), 2),
                }
            )
        for s in inst.get("nas_share_up", []):
            cid = _comp_id(s, "share")
            if cid:
                nas_up[cid] = s.value >= 1.0
        for s in inst.get("nas_used_pct", []):
            cid = _comp_id(s, "share")
            if cid:
                nas_pct[cid] = round(float(s.value), 2)
        for s in inst.get("sentinel_probe_nas_ms", []):
            cid = _comp_id(s, "share")
            if cid and (s.labels.get("op") == "write" or cid not in nas_latency):
                nas_latency[cid] = round(float(s.value), 2)
        for s in inst.get("nas_latency_ms", []):
            cid = _comp_id(s, "share")
            if cid and cid not in nas_latency:
                nas_latency[cid] = round(float(s.value), 2)

    nas_range = res["nas_range"]
    if isinstance(nas_range, StoreUnavailable):
        degraded = True
    else:
        for s in nas_range:
            cid = _comp_id(s, "share")
            if cid:
                nas_series[cid].append(s)

    vips = []
    shares = []
    for cid, comp in store.current.components.items():
        app_id = cid.split("/", 1)[0]
        if comp.kind == "avi_vs":
            resp = p95_ms.get(cid)
            local = local_ms_by_app.get(app_id)
            vip_vs_local = round(resp - local, 2) if (resp is not None and local is not None) else None
            vips.append(
                {
                    "id": cid,
                    "app": app_id,
                    "name": comp.name,
                    "up": avi_up.get(cid),
                    "pool_up": pool_up.get(cid),
                    "pool_total": pool_total.get(cid),
                    "p95_ms": resp,
                    "vip_vs_local_ms": vip_vs_local,
                }
            )
        elif comp.kind == "nas_share":
            shares.append(
                {
                    "id": cid,
                    "app": app_id,
                    "name": comp.name,
                    "up": nas_up.get(cid),
                    "used_pct": nas_pct.get(cid),
                    "latency_ms": nas_latency.get(cid),
                    "days_until_full": _days_until_full(nas_series.get(cid, [])),
                }
            )

    out: dict = {"virtual_services": vips, "nas_shares": shares, "degraded": degraded}
    if network_paths:
        out["network_paths"] = network_paths
    return out
