from dataclasses import asdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.health.rollup import CODE_TO_STATUS, ComponentState, app_status, apply_switches, fetch_down_kinds, mark_stale
from sentinel.switches import switches_for_request
from sentinel.inventory.loader import InventoryStore
from sentinel.stores.metrics import MetricsClient, StoreUnavailable

router = APIRouter(prefix="/api/health", tags=["health"])

_CODE_TO_STATUS = CODE_TO_STATUS


@router.get("")
@cached_view(15.0)
def get_health(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    inv = store.current
    now = datetime.now(timezone.utc)

    degraded = False
    raw_states: dict[str, ComponentState] = {}

    try:
        samples = metrics.instant("max by (sentinel_component) (sentinel_component_status)")
        for sample in samples:
            cid = sample.labels.get("sentinel_component")
            if not cid:
                continue
            status = _CODE_TO_STATUS.get(int(sample.value), "no_data")
            raw_states[cid] = ComponentState(
                component_id=cid,
                status=status,
                last_seen=sample.at,
                reason=None if status == "healthy" else status,
            )
    except StoreUnavailable:
        degraded = True

    raw_states = fetch_down_kinds(metrics, raw_states)
    states = apply_switches(mark_stale(raw_states, now), inv, switches_for_request(request))
    apps = [asdict(app_status(app_id, states, inv)) for app_id in inv.apps]

    issues = []
    for cid in inv.components:
        st = states.get(cid)
        if st is None:
            issues.append(
                {
                    "component_id": cid,
                    "status": "no_data",
                    "reason": "Metrics store unreachable" if degraded else "No data received",
                }
            )
        elif st.status != "healthy":
            issues.append(
                {
                    "component_id": cid,
                    "status": st.status,
                    "reason": st.reason or st.status,
                    "down_kind": st.down_kind,
                }
            )

    return {"apps": apps, "issues": issues, "degraded": degraded}
