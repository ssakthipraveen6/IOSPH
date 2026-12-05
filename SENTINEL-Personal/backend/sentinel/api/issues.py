"""``GET /api/issues``: open Jira and GitHub issues per app (filled by the sync_issues job)."""
from __future__ import annotations

from datetime import datetime, timezone
import re

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.demo.guard import hide_demo
from sentinel.envscope import request_scope
from sentinel.issues.models import IssueRow
from sentinel.issues.sync import STATUS_SECTION
from sentinel.settings_store import SettingRow

router = APIRouter(prefix="/api/issues", tags=["issues"])

STALE_DAYS = 30
_RANK = {
    "blocker": 0, "highest": 0, "critical": 0, "p0": 0, "sev0": 0, "sev1": 0,
    "p1": 1, "high": 1, "major": 1, "sev2": 1,
    "p2": 2, "medium": 2, "normal": 2, "sev3": 2,
    "p3": 3, "low": 3, "minor": 3, "sev4": 3,
    "p4": 4, "lowest": 4, "trivial": 4,
}


def priority_rank(priority: str | None) -> int:
    """0 = most urgent ... 4 = least; 5 = no priority."""
    if not priority:
        return 5
    word = re.sub(r"^priority[:/ _-]", "", priority.strip().lower())
    return _RANK.get(word.split()[0] if word else "", 5)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


@router.get("")
@cached_view(60.0)
def get_issues(
    request: Request,
    app: str | None = Query(default=None, max_length=100),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    settings = request.app.state.settings
    scope = request_scope(request)
    now = datetime.now(timezone.utc)

    rows = [r for r in session.scalars(select(IssueRow)).all() if scope.has_home_app(r.app) and (app is None or r.app == app)]
    rows = hide_demo(rows, lambda r: r.app)

    items = []
    by_app: dict[str, dict] = {}
    for r in rows:
        rank = priority_rank(r.priority)
        updated = r.updated_at or r.created_at
        if updated is not None and updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        stale = updated is not None and (now - updated).days >= STALE_DAYS
        items.append({
            "id": r.id, "app": r.app, "source": r.source, "key": r.key, "title": r.title, "status": r.status,
            "priority": r.priority, "priority_rank": rank, "kind": r.kind, "assignee": r.assignee,
            "labels": list(r.labels or []), "url": r.url, "created_at": _iso(r.created_at),
            "updated_at": _iso(r.updated_at), "stale": stale,
        })
        a = by_app.setdefault(r.app, {"app": r.app, "jira": 0, "github": 0, "total": 0, "urgent": 0, "unassigned": 0, "stale": 0})
        a[r.source] = a.get(r.source, 0) + 1
        a["total"] += 1
        a["urgent"] += 1 if rank <= 1 else 0
        a["unassigned"] += 1 if not r.assignee else 0
        a["stale"] += 1 if stale else 0
    items.sort(key=lambda i: (i["priority_rank"], -(datetime.fromisoformat(i["updated_at"].replace("Z", "+00:00")).timestamp() if i["updated_at"] else 0)))

    status_row = session.get(SettingRow, STATUS_SECTION)
    sync = []
    for k, v in sorted((status_row.data if status_row else {}).items()):
        s_app, _, source = k.partition(":")
        if (app is None or s_app == app) and scope.has_home_app(s_app):
            sync.append({"app": s_app, "source": source, **v})
    sync = hide_demo(sync, lambda s: s["app"])

    return {
        "items": items,
        "summary": {
            "total": len(items),
            "jira": sum(1 for i in items if i["source"] == "jira"),
            "github": sum(1 for i in items if i["source"] == "github"),
            "urgent": sum(1 for i in items if i["priority_rank"] <= 1),
            "unassigned": sum(1 for i in items if not i["assignee"]),
            "stale": sum(1 for i in items if i["stale"]),
            "by_app": sorted(by_app.values(), key=lambda a: (-a["urgent"], -a["total"], a["app"])),
        },
        "sources": {
            "jira": {"configured": bool(settings.jira_url), "url": settings.jira_url or None},
            "github": {"configured": bool(settings.github_api_url), "url": settings.github_api_url or None},
        },
        "sync": sync,
        "stale_days": STALE_DAYS,
    }
