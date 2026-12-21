"""Kubernetes cluster, namespace, and workload/pod APIs."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, APIRouter, Depends, Request

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.inventory.loader import InventoryStore
from sentinel.stores.fanout import gather
from sentinel.stores.logs import LogQuery, LogStore
from sentinel.stores.metrics import MetricsClient, StoreUnavailable
from sentinel.switches import switches_for_request

router = APIRouter(prefix="/api/kubernetes", tags=["kubernetes"])

_WARNING_REASONS = frozenset(
    {"OOMKilled", "CrashLoopBackOff", "BackOff", "Evicted", "FailedScheduling", "ErrImagePull", "FailedMount", "ProvisioningFailed"}
)


def _hidden_namespaces(request: Request) -> set[str]:
    inv = request.app.state.inventory_store.current
    sw = switches_for_request(request)
    return {
        app_id
        for app_id, app in inv.apps.items()
        if not app.enabled or not sw.is_on("app", app_id)
    }


def _require_cluster_in_env(request: Request, cluster: str) -> None:
    """404 for a cluster of the other environment (PROD/STG toggle)."""
    inv = request.app.state.inventory_store.current
    everything = getattr(request.app.state.inventory_store, "everything", inv)
    known_here = cluster in inv.components or cluster in inv.shared
    known_anywhere = cluster in everything.components or cluster in everything.shared
    if known_anywhere and not known_here:
        raise HTTPException(
            status_code=404,
            detail=f"Cluster {cluster} belongs to the other environment; switch PROD/STG in the header to see it",
        )


@router.get("")
@cached_view(15.0)
def list_clusters(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    hidden = _hidden_namespaces(request)

    nodes_by_cluster: dict[str, list[dict]] = {}
    pods_by_cluster: dict[str, list[dict]] = {}
    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)
    res = gather(
        {
            "nodes": lambda: metrics.instant("kube_node_status_condition"),
            "pods": lambda: metrics.instant("kube_pod_status_phase"),
        },
        timeout_s=timeout_s,
    )
    if not isinstance(res["nodes"], StoreUnavailable):
        for s in res["nodes"]:
            cid = s.labels.get("cluster") or s.labels.get("component") or ""
            nodes_by_cluster.setdefault(cid, []).append(
                {
                    "node": s.labels.get("node", ""),
                    "condition": s.labels.get("condition", "Ready"),
                    "ready": s.value >= 1.0,
                }
            )
    if not isinstance(res["pods"], StoreUnavailable):
        for s in res["pods"]:
            cid = s.labels.get("cluster") or s.labels.get("component") or ""
            ns = s.labels.get("namespace", "default")
            if ns in hidden:
                continue
            phase = s.labels.get("phase", "")
            if phase in ("Failed", "Pending", "Unknown") and s.value >= 1.0:
                pods_by_cluster.setdefault(cid, []).append(
                    {
                        "pod": s.labels.get("pod", ""),
                        "namespace": ns,
                        "phase": phase,
                    }
                )

    clusters = [
        {
            "id": cid,
            "name": comp.name,
            "nodes": nodes_by_cluster.get(cid, []),
            "unhealthy_pods": pods_by_cluster.get(cid, []),
        }
        for cid, comp in store.current.components.items()
        if comp.kind == "k8s_cluster"
    ]
    # Clusters shared by several apps live in shared.yaml, not in an app file.
    clusters += [
        {
            "id": sid,
            "name": item.name,
            "shared": True,
            "nodes": nodes_by_cluster.get(sid, []),
            "unhealthy_pods": pods_by_cluster.get(sid, []),
        }
        for sid, item in store.current.shared.items()
        if item.kind == "k8s_cluster"
    ]
    return {"clusters": clusters}


@router.get("/{cluster}")
def get_cluster_detail(
    cluster: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict[str, Any]:
    _require_cluster_in_env(request, cluster)
    metrics: MetricsClient = request.app.state.metrics
    hidden = _hidden_namespaces(request)

    nodes: list[dict] = []
    ns_counts: dict[str, dict[str, int]] = {}
    pvcs: list[dict] = []
    quotas: list[dict] = []

    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)
    res = gather(
        {
            "nodes": lambda: metrics.instant("kube_node_status_condition"),
            "pods": lambda: metrics.instant("sum by (cluster, namespace, phase) (kube_pod_status_phase)"),
            "pvcs": lambda: metrics.instant("k8s_volume_used_ratio"),
        },
        timeout_s=timeout_s,
    )

    if not isinstance(res["nodes"], StoreUnavailable):
        for s in res["nodes"]:
            c = s.labels.get("cluster") or s.labels.get("component") or ""
            if c and c != cluster:
                continue
            nodes.append({"node": s.labels.get("node", ""), "condition": s.labels.get("condition", "Ready"), "ready": s.value >= 1.0})

    if not isinstance(res["pods"], StoreUnavailable):
        for s in res["pods"]:
            c = s.labels.get("cluster") or s.labels.get("component") or ""
            if c and c != cluster:
                continue
            ns = s.labels.get("namespace", "default")
            if ns in hidden:
                continue
            phase = s.labels.get("phase", "Unknown")
            ns_counts.setdefault(ns, {})[phase] = ns_counts.get(ns, {}).get(phase, 0) + int(s.value)

    if not isinstance(res["pvcs"], StoreUnavailable):
        for s in res["pvcs"]:
            c = s.labels.get("cluster") or ""
            if c and c != cluster:
                continue
            ns = s.labels.get("namespace", "default")
            if ns in hidden:
                continue
            pvcs.append(
                {
                    "namespace": ns,
                    "pvc": s.labels.get("persistentvolumeclaim", ""),
                    "used_pct": round(s.value * 100.0, 1),
                }
            )

    pvcs.sort(key=lambda x: -x["used_pct"])
    namespaces = [{"namespace": ns, "phases": phases} for ns, phases in sorted(ns_counts.items())]
    return {"cluster": cluster, "nodes": nodes, "namespaces": namespaces, "pvcs": pvcs[:20], "quotas": quotas}


@router.get("/{cluster}/namespaces/{ns}")
def get_namespace_detail(
    cluster: str,
    ns: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict[str, Any]:
    _require_cluster_in_env(request, cluster)
    if ns in _hidden_namespaces(request):
        return {"cluster": cluster, "namespace": ns, "workloads": [], "pods": []}

    metrics: MetricsClient = request.app.state.metrics
    pods: list[dict] = []
    workloads_map: dict[str, dict] = {}
    try:
        for s in metrics.instant("kube_pod_status_phase"):
            if s.labels.get("namespace") != ns:
                continue
            pod_name = s.labels.get("pod", "")
            wl_name = s.labels.get("workload") or pod_name.rsplit("-", 1)[0]
            phase = s.labels.get("phase", "Unknown")
            pods.append({"pod": pod_name, "workload": wl_name, "phase": phase, "node": s.labels.get("node", "")})
            wl = workloads_map.setdefault(wl_name, {"name": wl_name, "desired": 0, "ready": 0})
            wl["desired"] += 1
            if phase == "Running":
                wl["ready"] += 1
    except StoreUnavailable:
        pass

    return {"cluster": cluster, "namespace": ns, "workloads": list(workloads_map.values()), "pods": pods}


@router.get("/{cluster}/namespaces/{ns}/workloads/{name}")
def get_workload_detail(
    cluster: str,
    ns: str,
    name: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict[str, Any]:
    _require_cluster_in_env(request, cluster)
    if ns in _hidden_namespaces(request):
        return {"cluster": cluster, "namespace": ns, "workload": name, "pods": [], "warning_events": []}

    metrics: MetricsClient = request.app.state.metrics
    log_store: LogStore | None = getattr(request.app.state, "log_store", None)
    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)
    now = datetime.now(timezone.utc)
    calls: dict = {"pods": lambda: metrics.instant("kube_pod_status_phase")}
    if log_store is not None:
        calls["logs"] = lambda: log_store.search(LogQuery(start=now - timedelta(hours=1), end=now, limit=500))
    res = gather(calls, timeout_s=timeout_s)

    pods: list[dict] = []
    if not isinstance(res["pods"], StoreUnavailable):
        for s in res["pods"]:
            if s.labels.get("namespace") != ns:
                continue
            pod_name = s.labels.get("pod", "")
            wl_name = s.labels.get("workload") or pod_name.rsplit("-", 1)[0]
            if wl_name == name:
                pods.append({"pod": pod_name, "phase": s.labels.get("phase", "Unknown"), "restarts": 0})

    warning_events: list[dict] = []
    if "logs" in res and not isinstance(res["logs"], StoreUnavailable):
        for line in res["logs"]:
            attrs = line.attributes or {}
            reason = str(attrs.get("reason", ""))
            ev_ns = str(attrs.get("namespace", line.app))
            ev_wl = str(attrs.get("workload", ""))
            if ev_ns == ns and (not ev_wl or ev_wl == name) and (reason in _WARNING_REASONS or line.level in ("WARN", "ERROR")):
                warning_events.append({"at": line.at.isoformat(), "reason": reason, "message": line.message})

    return {"cluster": cluster, "namespace": ns, "workload": name, "pods": pods, "warning_events": warning_events}
