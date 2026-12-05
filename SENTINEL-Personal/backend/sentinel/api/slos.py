from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request

from sentinel.envscope import request_scope, scoped_range
from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.inventory.loader import InventoryStore
from sentinel.slo import SLO, burn
from sentinel.stores.metrics import MetricsClient, StoreUnavailable

router = APIRouter(prefix="/api/slos", tags=["slos"])


@router.get("")
@cached_view(60.0)
def list_slos(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=30)

    samples_by_app: dict[str, list[float]] = {}
    try:
        for item in scoped_range(metrics, "sentinel_component_status", start, end, 3600, request_scope(request)):
            app_id = item.labels.get("sentinel_app")
            if not app_id:
                continue
            if hasattr(item, "points"):
                for _ts, val in item.points:
                    samples_by_app.setdefault(app_id, []).append(val)
            else:
                samples_by_app.setdefault(app_id, []).append(item.value)
    except StoreUnavailable:
        pass

    slos = []
    for app_id, app_file in store.current.apps.items():
        slo = SLO(app=app_id, objective=app_file.slo_objective)
        vals = samples_by_app.get(app_id)
        if not vals:
            slos.append(
                {
                    "app": app_id,
                    "objective": slo.objective,
                    "sli": None,
                    "budget_left_pct": None,
                    "burn_rate_1h": None,
                    "burn_rate_6h": None,
                    "fast_alert": False,
                    "slow_alert": False,
                    "state": "no_data",
                    "reason": "No availability samples yet",
                }
            )
            continue
        # sentinel_component_status: 0 healthy, 1 warning, 2 critical (no data is also written as 2),
        # 3 maintenance, 4 disabled.
        # Down means critical or no data (2). Maintenance (3) is planned, so it is not down.
        # Disabled time is left out. Same rule as the reports and the management summary.
        counted = [v for v in vals if v != 4]
        if not counted:
            counted = [0.0]
        down_frac = sum(1 for v in counted if v == 2) / len(counted)
        downtime_min = down_frac * slo.window_days * 1440.0
        b = burn(slo, downtime_min=downtime_min)
        if b.get("fast_alert") or (b.get("budget_left_pct") is not None and b["budget_left_pct"] <= 0):
            state = "critical"
        elif b.get("slow_alert") or (b.get("budget_left_pct") is not None and b["budget_left_pct"] < 25):
            state = "warning"
        else:
            state = "ok"
        slos.append({"app": app_id, "objective": slo.objective, "state": state, **b})
    return {"slos": slos}
