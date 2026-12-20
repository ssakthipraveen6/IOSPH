"""``GET /api/shared-infra``: shared infra other teams own, and the incidents it caused us.

For every shared item in ``inventory/shared.yaml`` (in the current environment):
owner team, how SENTINEL watches it (L0 outside-in / L1 read-only), its status now, and
for the chosen period the incidents it caused to our apps (count, P1/P2, minutes, apps
hit) plus the incident log. Attribution rules are in sentinel/sharedinfra.py.

Each source is read on its own: if ServiceNow or the metrics store is down the rest is
still returned and ``sources`` says what is missing.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Iterator

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertRow
from sentinel.api.cache import cached_view
from sentinel.approvals.requests import RequestRow
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.correlate.engine import ProblemRow
from sentinel.correlate.missed import ci_owners
from sentinel.db import get_session
from sentinel.demo.guard import hide_demo
from sentinel.envscope import request_scope
from sentinel.inventory.depmap import build_dependency_map
from sentinel.inventory.links import load_links
from sentinel.sharedinfra import MATCH_WINDOW, WATCH_BY_KIND, attribute, summarise

router = APIRouter(prefix="/api/shared-infra", tags=["shared-infra"])
logger = logging.getLogger(__name__)

# How a shared item's status was worked out (inventory/shared_status.py) -> is it watched.
_WATCHED_SOURCES = {"alert", "check", "derived"}


@contextmanager
def servicenow_client(request: Request) -> Iterator[Any]:
    """The app's ServiceNow client, or one built from settings (closed afterwards); None when
    ServiceNow is not configured or still holds the example URL."""
    snow = getattr(request.app.state, "servicenow", None)
    if snow is not None:
        yield snow
        return
    from sentinel.itsm.servicenow import ServiceNow
    from sentinel.secrets import get_secret
    from sentinel.setup_check import is_placeholder

    settings = request.app.state.settings
    url = getattr(settings, "servicenow_url", "")
    # The shipped FILL-... URL means "not set up yet": no call, no retries, no wait.
    if not url or (is_placeholder(url) and not getattr(settings, "alert_on_placeholder_endpoints", False)):
        yield None
        return

    client = ServiceNow(
        settings.servicenow_url,
        get_secret(settings.servicenow_user_secret),
        get_secret(settings.servicenow_password_secret),
    )
    try:
        yield client
    finally:
        client.close()


def shared_infra_report(
    request: Request, session: Session, days: int, now: datetime | None = None, user: Any = None
) -> dict[str, Any]:
    """The report behind the endpoint (also used by the Leadership summary)."""
    from sentinel.api.app_map import _add_shared_states, _fetch_states_safe

    now = now or datetime.now(timezone.utc)
    start = now - timedelta(days=days)
    inv = request.app.state.inventory_store.current
    scope = request_scope(request)
    sources: dict[str, str] = {"sentinel": "ok", "servicenow": "ok", "status": "ok"}

    shared = {sid: item for sid, item in inv.shared.items() if sid in scope.shared}
    known_apps = {a for a, f in inv.apps.items() if scope.has_app(a) and getattr(f, "enabled", True)}
    dep_map = build_dependency_map(inv, load_links(session, now), now=now, max_age_days=inv.correlation.link_max_age_days)
    apps_using = {sid: dep_map.apps_using(f"shared/{sid}") & known_apps for sid in shared}
    owners = ci_owners(inv)
    tool_cis = {ci: app for ci, (app, _comp) in owners.items() if app is not None and app in known_apps}
    shared_cis = [str(item.snow_ci) for item in shared.values() if item.snow_ci]

    problems = session.scalars(select(ProblemRow).where(ProblemRow.started_at >= start)).all()
    problems = hide_demo(problems, lambda p: p.id)
    alerts = session.scalars(
        select(AlertRow).where(
            AlertRow.started_at <= now,
            or_(AlertRow.ended_at.is_(None), AlertRow.ended_at >= start - MATCH_WINDOW),
        )
    ).all()
    alerts = [a for a in alerts if a.component_id.split("/", 1)[0] in known_apps or a.component_id.startswith("shared/")]
    our_inc_by_problem: dict[str, str] = {}
    priority_by_problem: dict[str, int] = {}
    for r in session.scalars(
        select(RequestRow).where(RequestRow.kind == "incident", RequestRow.created_at >= start - timedelta(days=1))
    ).all():
        subj = r.subject or {}
        if subj.get("problem_id") and subj.get("incident_number"):
            our_inc_by_problem[str(subj["problem_id"])] = str(subj["incident_number"])
        if subj.get("problem_id") and r.priority in (1, 2, 3, 4, 5):
            priority_by_problem[str(subj["problem_id"])] = int(r.priority)

    incidents: list[Any] = []
    with servicenow_client(request) as snow:
        if snow is None:
            sources["servicenow"] = "not_configured"
        elif shared_cis:
            try:
                incidents = snow.incidents(sorted(set(shared_cis) | set(tool_cis)), start, now)
            except Exception as exc:  # noqa: BLE001 - ServiceNow down must not hide SENTINEL's own data
                logger.warning("shared-infra: ServiceNow incidents not read: %s", exc)
                sources["servicenow"] = "unavailable"
    incidents = hide_demo(incidents, lambda i: i.number)

    rows = attribute(
        shared=shared, known_apps=known_apps, apps_using=apps_using, tool_cis=tool_cis,
        problems=problems, alerts=alerts, incidents=incidents,
        our_inc_by_problem=our_inc_by_problem, start=start, now=now, priority_by_problem=priority_by_problem,
    )
    per_item = summarise(rows, shared, now)

    states: dict[str, Any] = {}
    try:
        states, degraded = _fetch_states_safe(request, user, now)
        if degraded:
            sources["status"] = "unavailable"
        _add_shared_states(request, session, states, now, historical=False)
    except Exception as exc:  # noqa: BLE001
        logger.warning("shared-infra: status not read: %s", exc)
        sources["status"] = "unavailable"

    names = {sid: item.name for sid, item in shared.items()}
    items: list[dict[str, Any]] = []
    for sid, item in sorted(shared.items()):
        level, how = WATCH_BY_KIND.get(item.kind, ("L0", "Checks from our side"))
        st = states.get(f"shared/{sid}")
        status = str(getattr(st, "status", "no_data")) if st is not None else "no_data"
        src = str(getattr(st, "source", "none")) if st is not None else "none"
        items.append({
            "id": sid,
            "name": item.name,
            "kind": item.kind,
            "owner_group": item.owner_group,
            "snow_ci": item.snow_ci,
            "enabled": bool(item.enabled),
            "off_reason": item.reason if not item.enabled else None,
            "level": level,
            "how": how,
            "watched": src in _WATCHED_SOURCES,
            "status": status,
            "status_source": src,
            "status_reason": str(getattr(st, "reason", "")) if st is not None else "status not read",
            "apps_using": sorted(apps_using.get(sid, set())),
            **per_item[sid],
        })
    items.sort(key=lambda i: (-i["minutes"], -i["incidents"], i["name"]))

    log = [r.as_dict(now, names) for r in rows]
    return {
        "days": days,
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "match_window_minutes": int(MATCH_WINDOW.total_seconds() // 60),
        "sources": sources,
        "totals": {
            "items": len(items),
            "watched": sum(1 for i in items if i["watched"]),
            "hurting_now": sum(1 for i in items if i["status"] in ("critical", "warning")),
            "incidents": len(rows),
            "p1": sum(1 for r in rows if r.priority == "P1"),
            "p2": sum(1 for r in rows if r.priority == "P2"),
            "minutes": sum(r.minutes(now) for r in rows),
            "apps_hit": sorted({t for r in rows for t in r.tools}),
        },
        "items": items,
        "incidents": log,
    }


@router.get("")
@cached_view(300.0)
def get_shared_infra(
    request: Request,
    days: int = Query(default=90, ge=1, le=366),
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    return shared_infra_report(request, session, days, user=user)
