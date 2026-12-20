"""``GET /api/risks``: what may break next (see sentinel/correlate/risks.py).

Each part is read on its own; a part whose store is down is listed in ``unavailable``
and the others are still returned.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.correlate import risks as R
from sentinel.db import get_session
from sentinel.demo.guard import hide_demo
from sentinel.envscope import request_scope
from sentinel.inventory.depmap import build_dependency_map
from sentinel.inventory.links import load_links
from sentinel.itsm.models import ChangeRow, changes_between

router = APIRouter(prefix="/api/risks", tags=["risks"])
logger = logging.getLogger(__name__)


@router.get("")
@cached_view(300.0)
def get_risks(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    from sentinel.api.capacity import capacity_items
    from sentinel.api.licences import licence_data

    inv = request.app.state.inventory_store.current
    now = datetime.now(timezone.utc)
    dep_map = build_dependency_map(inv, load_links(session, now), now=now, max_age_days=inv.correlation.link_max_age_days)
    scope = request_scope(request)
    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)
    items: list[dict] = []
    unavailable: list[str] = []

    try:
        items += R.runway_risks(capacity_items(request.app.state.metrics, scope, timeout_s, 30), dep_map, now)
    except Exception:  # noqa: BLE001 - one part failing must not hide the others
        logger.exception("risks: capacity forecast failed")
        unavailable.append("runway")
    try:
        lic = licence_data(request, session)
        items += R.expiry_risks(lic["licences"], lic["certificates"], dep_map, lic.get("credentials") or [])
    except Exception:  # noqa: BLE001
        logger.exception("risks: licences failed")
        unavailable.append("expiry")
    changes: list[ChangeRow] = list(session.scalars(changes_between(now, now + timedelta(hours=R.CHANGE_HOURS))).all())
    changes = hide_demo(changes, lambda c: c.number)
    items += R.change_risks(changes, inv, dep_map, now)
    items += R.single_point_risks(dep_map)

    items = [r for r in items if not r["apps"] or any(scope.has_app(a) for a in r["apps"])]
    ordered = R.order_risks(items)
    return {
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "items": ordered,
        "counts": {k: sum(1 for r in ordered if r["kind"] == k) for k in ("runway", "expiry", "change", "single_point")},
        "unavailable": unavailable,
    }
