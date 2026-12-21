"""Network paths of one app, worked out from the inventory (final plan D1)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.inventory.paths import derive_paths

router = APIRouter(tags=["network-paths"])


@router.get("/api/apps/{app_id}/network-paths")
def get_app_network_paths(
    app_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    inv = request.app.state.inventory_store.current
    if app_id not in inv.apps:
        raise HTTPException(status_code=404, detail=f"Unknown app '{app_id}'")
    all_paths = derive_paths(inv)
    prefix = f"{app_id}/"
    app_node = f"app:{app_id}"
    filtered = [
        {
            "id": p.id,
            "src": p.src,
            "dst": p.dst,
            "host": p.host,
            "port": p.port,
            "protocol": p.protocol,
            "source": p.source,
            "expect": p.expect,
            "checks": p.checks,
        }
        for p in all_paths
        if p.src == app_node or p.src.startswith(prefix) or p.dst.startswith(prefix)
    ]
    return {"app": app_id, "paths": filtered}
