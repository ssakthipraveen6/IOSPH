from collections import defaultdict
from datetime import datetime, timedelta, timezone
import threading
import time

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.audit import ViewUsageRow, list_events
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session

router = APIRouter(prefix="/api/audit", tags=["audit"])

# Throttle writes: max 1 row per (username, view_id) per 60 seconds.
_VIEW_THROTTLE_S = 60.0
_THROTTLE_LOCK = threading.Lock()
_LAST_VIEW_AT: dict[tuple[str, str], float] = {}


class ViewUsageBody(BaseModel):
    view_id: str = Field(min_length=1, max_length=120)
    env: str = Field(default="staging", max_length=32)


def _reset_usage_throttle() -> None:
    with _THROTTLE_LOCK:
        _LAST_VIEW_AT.clear()


@router.get("")
def get_audit(
    actor: str | None = Query(default=None),
    action: str | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    _user: SessionUser = Depends(require_role(Role.admin)),
    session: Session = Depends(get_session),
) -> dict:
    from sentinel.demo.guard import hide_demo

    events = hide_demo(
        list_events(
            session,
            limit=limit,
            actor=actor,
            action_prefix=action,
            since=since,
            until=until,
        ),
        lambda e: e.actor,
    )
    return {
        "events": [
            {
                "id": e.id,
                "at": e.at.isoformat().replace("+00:00", "Z"),
                "actor": e.actor,
                "action": e.action,
                "target": e.target,
                "detail": e.detail,
            }
            for e in events
        ]
    }


@router.post("/view")
def record_view_usage(
    body: ViewUsageBody,
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    """Record a throttled view open event for adoption & usage analytics."""
    vid = body.view_id.strip().lower()[:120]
    key = (user.username, vid)
    now_mono = time.monotonic()
    with _THROTTLE_LOCK:
        last = _LAST_VIEW_AT.get(key)
        if last is not None and (now_mono - last) < _VIEW_THROTTLE_S:
            return {"recorded": False, "throttled": True}
        _LAST_VIEW_AT[key] = now_mono
    session.add(
        ViewUsageRow(
            username=user.username,
            view_id=vid,
            env=body.env.strip() or "staging",
            opened_at=datetime.now(timezone.utc),
        )
    )
    session.commit()
    return {"recorded": True, "throttled": False}


@router.get("/usage")
def get_view_usage(
    days: int = Query(default=30, ge=1, le=365),
    _user: SessionUser = Depends(require_role(Role.admin)),
    session: Session = Depends(get_session),
) -> dict:
    """Aggregate view opens by view, by user, and by (user, view)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = list(
        session.scalars(select(ViewUsageRow).where(ViewUsageRow.opened_at >= cutoff)).all()
    )
    by_view: dict[str, dict] = {}
    by_user: dict[str, dict] = {}
    by_uv: dict[tuple[str, str], dict] = {}
    view_users: dict[str, set[str]] = defaultdict(set)
    user_views: dict[str, set[str]] = defaultdict(set)

    for r in rows:
        ts = r.opened_at.isoformat().replace("+00:00", "Z")
        view_users[r.view_id].add(r.username)
        user_views[r.username].add(r.view_id)

        v = by_view.setdefault(r.view_id, {"view_id": r.view_id, "opens": 0, "unique_users": 0, "last_opened_at": ts})
        v["opens"] += 1
        if ts > v["last_opened_at"]:
            v["last_opened_at"] = ts

        u = by_user.setdefault(r.username, {"username": r.username, "opens": 0, "views": 0, "last_opened_at": ts})
        u["opens"] += 1
        if ts > u["last_opened_at"]:
            u["last_opened_at"] = ts

        uv_key = (r.username, r.view_id)
        uv = by_uv.setdefault(uv_key, {"username": r.username, "view_id": r.view_id, "opens": 0, "last_opened_at": ts})
        uv["opens"] += 1
        if ts > uv["last_opened_at"]:
            uv["last_opened_at"] = ts

    for vid, entry in by_view.items():
        entry["unique_users"] = len(view_users[vid])
    for uname, entry in by_user.items():
        entry["views"] = len(user_views[uname])

    return {
        "days": days,
        "active_users": len(by_user),
        "total_opens": len(rows),
        "by_view": sorted(by_view.values(), key=lambda x: (-x["opens"], x["view_id"])),
        "by_user": sorted(by_user.values(), key=lambda x: (-x["opens"], x["username"])),
        "by_user_view": sorted(by_uv.values(), key=lambda x: (-x["opens"], x["username"], x["view_id"]))[:200],
    }
