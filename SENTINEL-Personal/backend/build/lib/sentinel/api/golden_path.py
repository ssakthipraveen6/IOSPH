"""Golden paths: the ordered delivery chains from inventory/golden-path.yaml, with live status."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request

from sentinel.api.cache import cached_view
from sentinel.api.topology import request_states
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.health.rollup import app_status
from sentinel.stores.metrics import StoreUnavailable

router = APIRouter(prefix="/api/golden-path", tags=["golden-path"])


def golden_path_payload(inv: Any, states: dict[str, Any]) -> dict[str, Any]:
    """``{"configured": bool, "paths": [...]}``; each step carries the app's name, category and status."""
    paths = []
    for gp in inv.golden_paths:
        steps = []
        for app_id in gp.steps:
            app_file = inv.apps.get(app_id)
            if app_file is None:
                continue
            steps.append(
                {
                    "app": app_id,
                    "name": app_file.name or app_id,
                    "category": getattr(app_file, "category", None),
                    "status": app_status(app_id, states, inv).status,
                }
            )
        worst = "healthy"
        rank = {"critical": 3, "warning": 2, "no_data": 1, "healthy": 0}
        for st in steps:
            if rank.get(st["status"], 1) > rank.get(worst, 0):
                worst = st["status"]
        paths.append({"id": gp.id, "name": gp.name, "status": worst if steps else "no_data", "steps": steps})
    return {"configured": bool(inv.golden_paths), "paths": paths}


@router.get("")
@cached_view(15.0)
def get_golden_path(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict[str, Any]:
    inv = request.app.state.inventory_store.current
    try:
        states = request_states(request, datetime.now(timezone.utc))
    except StoreUnavailable:
        states = {}
    return golden_path_payload(inv, states)
