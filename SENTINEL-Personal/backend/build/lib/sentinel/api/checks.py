from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from sentinel.api.cache import cached_view
from sentinel.api.topology import request_states
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.inventory.loader import InventoryStore
from sentinel.stores.fanout import gather
from sentinel.stores.metrics import MetricsClient, StoreUnavailable

router = APIRouter(prefix="/api/checks", tags=["checks"])

_REASON_TEXT = {
    "tls": "TLS or certificate error",
    "auth_failed": "Refused our credentials",
    "dns": "Host name does not resolve",
    "refused": "Connection refused",
    "timeout": "Timed out",
    "breaker_open": "Paused after repeated failures",
    "secret_missing": "Secret not available",
    "http_error": "Bad HTTP status",
    "error": "Request failed",
}


@router.get("")
@cached_view(15.0)
def list_checks(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    now = datetime.now(timezone.utc)
    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)
    res = gather(
        {
            "states": lambda: request_states(request, now),
            "history": lambda: metrics.instant("avg_over_time((sentinel_component_status == bool 0)[24h:5m]) * 100"),
            "duration": lambda: metrics.instant("max by (sentinel_component) (url_response_ms)"),
            "reasons": lambda: metrics.instant("max by (sentinel_component, reason) (url_up_reason)"),
        },
        timeout_s=timeout_s,
    )
    states = {} if isinstance(res["states"], StoreUnavailable) else res["states"]

    history: dict[str, float] = {}
    if not isinstance(res["history"], StoreUnavailable):
        for s in res["history"]:
            cid = s.labels.get("sentinel_component")
            if cid:
                history[cid] = round(float(s.value), 2)

    # Latest response time and failure reason per check component.
    duration: dict[str, float] = {}
    if not isinstance(res["duration"], StoreUnavailable):
        for s in res["duration"]:
            cid = s.labels.get("sentinel_component")
            if cid:
                duration[cid] = round(s.value, 1)

    reasons: dict[str, str] = {}
    if not isinstance(res["reasons"], StoreUnavailable):
        for s in res["reasons"]:
            cid = s.labels.get("sentinel_component")
            if cid and s.labels.get("reason"):
                reasons[cid] = _REASON_TEXT.get(s.labels["reason"], s.labels["reason"])

    rows = []
    for cid, comp in store.current.components.items():
        if comp.kind not in ("url", "custom_check"):
            continue
        st = states.get(cid)
        rows.append(
            {
                "id": cid,
                "name": comp.name,
                "kind": comp.kind,
                "status": st.status if st else "no_data",
                "last_run": st.last_seen.isoformat().replace("+00:00", "Z") if st and st.last_seen else None,
                "duration_ms": duration.get(cid),
                "message": (reasons.get(cid) if st and st.status in ("critical", "warning") else None)
                or (st.reason if st else None),
                "success_24h_pct": history.get(cid),
                "down_kind": st.down_kind if st else None,
            }
        )
    return {"checks": rows}
