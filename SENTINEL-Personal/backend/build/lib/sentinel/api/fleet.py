"""Agent fleet health API (GET /api/fleet)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.envscope import request_scope
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.fleet import AgentRow, AgentStatus, compute_fleet_states, load_pinned_agent_version
from sentinel.switches import switches_for_request

router = APIRouter(prefix="/api/fleet", tags=["fleet"])


@router.get("")
@cached_view(15.0)
def get_fleet(
    request: Request,
    state: str | None = None,
    app: str | None = None,
    region: str | None = None,
    limit: int = 100,
    offset: int = 0,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    scope = request_scope(request)
    db_rows = [r for r in session.scalars(select(AgentRow)).all() if scope.has_host(r.host)]
    if db_rows:
        items: list[AgentStatus] = [
            AgentStatus(
                host=r.host,
                app=r.app,
                os=r.os,
                region=r.region,
                last_seen=r.last_seen,
                agent_version=r.agent_version,
                config_hash=r.config_hash,
                probe_version=r.probe_version,
                state=r.state,  # type: ignore[arg-type]
                version_drift=r.version_drift,
                config_drift=r.config_drift,
            )
            for r in db_rows
        ]
    else:
        inv = request.app.state.inventory_store.current
        sw = switches_for_request(request)
        items = compute_fleet_states(
            inv,
            request.app.state.metrics,
            datetime.now(timezone.utc),
            switches=sw,
            pinned_agent_version=load_pinned_agent_version(),
        )

    by_state: dict[str, int] = {"reporting": 0, "silent": 0, "never_reported": 0, "unknown_host": 0}
    by_os: dict[str, int] = {}
    by_app: dict[str, int] = {}
    versions: dict[str, int] = {}

    for it in items:
        by_state[it.state] = by_state.get(it.state, 0) + 1
        os_key = it.os or "unknown"
        by_os[os_key] = by_os.get(os_key, 0) + 1
        if it.app:
            by_app[it.app] = by_app.get(it.app, 0) + 1
        ver = it.agent_version or "unknown"
        versions[ver] = versions.get(ver, 0) + 1

    filtered = items
    if state:
        filtered = [i for i in filtered if i.state == state]
    if app:
        filtered = [i for i in filtered if i.app == app]
    if region:
        filtered = [i for i in filtered if i.region == region]

    total = len(filtered)
    paged = [
        {
            "host": i.host,
            "app": i.app,
            "os": i.os,
            "region": i.region,
            "state": i.state,
            "last_seen": i.last_seen.isoformat() if i.last_seen else None,
            "agent_version": i.agent_version,
            "config_hash": i.config_hash,
            "probe_version": i.probe_version,
            "version_drift": i.version_drift,
            "config_drift": i.config_drift,
        }
        for i in filtered[offset : offset + limit]
    ]

    return {
        "totals": {
            "total": len(items),
            "by_state": by_state,
            "by_os": by_os,
            "by_app": by_app,
        },
        "versions": versions,
        "total_filtered": total,
        "limit": limit,
        "offset": offset,
        "hosts": paged,
    }
