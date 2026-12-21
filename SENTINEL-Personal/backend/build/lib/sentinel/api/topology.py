import threading
import time
import weakref
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.health.rollup import CODE_TO_STATUS, ComponentState, app_status, apply_switches, fetch_down_kinds, mark_stale
from sentinel.inventory.loader import InventoryStore
from sentinel.stores.metrics import MetricsClient, StoreUnavailable

router = APIRouter(prefix="/api/topology", tags=["topology"])

_CODE_TO_STATUS = CODE_TO_STATUS

_LAYER_MAP = {
    "avi_vs": "edge",
    "url": "edge",
    "server": "hosts",
    "k8s_cluster": "hosts",
    "database": "data",
    "nas_share": "data",
}


# Every page asks VictoriaMetrics for the same component states. Many people
# looking at SENTINEL at once share one answer for a few seconds instead of
# each sending the query again. Keyed by metrics client, so tests and the two
# sites never share data.
STATES_CACHE_TTL_S = 5.0
_states_cache: "weakref.WeakKeyDictionary[Any, tuple[float, dict[str, ComponentState]]]" = weakref.WeakKeyDictionary()
_states_lock = threading.Lock()


def _raw_states(metrics: MetricsClient, at: datetime | None = None) -> dict[str, ComponentState]:
    if at is not None:
        raw_hist: dict[str, ComponentState] = {}
        try:
            samples = metrics.instant("max by (sentinel_component) (sentinel_component_status)", time=at.timestamp())
        except TypeError:
            samples = metrics.instant("max by (sentinel_component) (sentinel_component_status)")
        for s in samples:
            cid = s.labels.get("sentinel_component")
            if cid:
                raw_hist[cid] = ComponentState(
                    component_id=cid,
                    status=_CODE_TO_STATUS.get(int(s.value), "no_data"),
                    last_seen=s.at,
                )
        return fetch_down_kinds(metrics, raw_hist, at=at)

    try:
        with _states_lock:
            hit = _states_cache.get(metrics)
    except TypeError:  # an object that cannot be weakly referenced: no cache
        hit = None
    if hit is not None and time.monotonic() - hit[0] < STATES_CACHE_TTL_S:
        return hit[1]
    raw: dict[str, ComponentState] = {}
    for s in metrics.instant("max by (sentinel_component) (sentinel_component_status)"):
        cid = s.labels.get("sentinel_component")
        if cid:
            raw[cid] = ComponentState(
                component_id=cid,
                status=_CODE_TO_STATUS.get(int(s.value), "no_data"),
                last_seen=s.at,
            )
    raw = fetch_down_kinds(metrics, raw)
    try:
        with _states_lock:
            _states_cache[metrics] = (time.monotonic(), raw)
    except TypeError:
        pass
    return raw


def _fetch_states(metrics: MetricsClient, now: datetime) -> dict[str, ComponentState]:
    try:
        raw = _raw_states(metrics)
    except StoreUnavailable:
        return {}
    return mark_stale(dict(raw), now)


def request_states(request: Request, now: datetime) -> dict[str, ComponentState]:
    """Component states for a web request, with switched-off components shown as disabled at once."""
    from sentinel.switches import switches_for_request

    states = _fetch_states(request.app.state.metrics, now)
    return apply_switches(states, request.app.state.inventory_store.current, switches_for_request(request))


@router.get("")
@cached_view(15.0)
def get_topology(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    inv = store.current
    states = request_states(request, datetime.now(timezone.utc))

    apps_out = []
    edges = []
    for app_id, app_file in inv.apps.items():
        layers: dict[str, list[dict]] = {"edge": [], "hosts": [], "data": [], "custom": []}
        for comp in app_file.components:
            cid = f"{app_id}/{comp.id}"
            st = states.get(cid)
            layer = _LAYER_MAP.get(comp.kind, "custom")
            layers[layer].append(
                {
                    "id": cid,
                    "name": comp.name,
                    "kind": comp.kind,
                    "status": st.status if st else "no_data",
                }
            )
        health = app_status(app_id, states, inv)
        apps_out.append(
            {
                "app": app_id,
                "name": app_file.name,
                "status": health.status,
                "layers": layers,
            }
        )
        for dep in app_file.depends_on_apps:
            edges.append({"from": f"app:{app_id}", "to": f"app:{dep}"})

    return {"apps": apps_out, "edges": edges, "problems": []}
