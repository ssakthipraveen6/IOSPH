from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.envscope import request_scope, scoped_range
from sentinel.alerts.engine import AlertRow
from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import changes_between
from sentinel.stores.metrics import MetricsClient, StoreUnavailable

router = APIRouter(prefix="/api/management", tags=["management"])


def _classify_issue_type(description: str) -> str:
    """Group a ticket or alert description into a human-readable issue category."""
    d = description.strip().lower()
    if not d:
        return "Other"
    rules: tuple[tuple[tuple[str, ...], str], ...] = (
        (("firmware", "upgrade", "patch", "version", "eol"), "Upgrade / Patching"),
        (("failover", "restart", "reboot", "evict"), "Failover / Restart"),
        (("disk", "storage", "nas", "volume", "inode", "snapshot", "space"), "Storage / Disk"),
        (("cpu", "memory", "heap", "oom", "slow", "latency", "resize", "pool"), "Performance / Capacity"),
        (("vip", "avi", "tls", "cert", "ssl", "dns", "network", "waf", "timeout"), "Network / TLS / VIP"),
        (("db", "postgres", "sql", "vacuum", "lock", "replication", "query"), "Database"),
        (("auth", "ldap", "sso", "permission", "access", "token", "login"), "Access / Auth"),
        (("down", "unavailable", "health", "probe", "503", "outage"), "Availability / Down"),
    )
    for keywords, label in rules:
        if any(k in d for k in keywords):
            return label
    return description.strip()[:36]


def compute_management_summary(
    app: str,
    changes: list[dict],
    incidents: list[dict],
    requests: int | None = None,
    availability_pct: float | None = None,
    ritms: int = 0,
) -> dict:
    app_incs = [i for i in incidents if i.get("app") == app]
    durations = [
        (i["resolved"] - i["started"]).total_seconds() / 60.0
        for i in app_incs
        if i.get("resolved") and i.get("started")
    ]
    mttr = round(sum(durations) / len(durations), 2) if durations else None

    followed = 0
    for chg in changes:
        if any(
            i.get("ci") == chg.get("ci")
            and chg.get("at") is not None
            and timedelta(0) <= (i["started"] - chg["at"]) <= timedelta(hours=24)
            for i in app_incs
        ):
            followed += 1

    causes = Counter(i.get("cause", "unknown") for i in app_incs)
    top_cause = causes.most_common(1)[0][0] if causes else None
    has_data = requests is not None or availability_pct is not None

    return {
        "app": app,
        "requests": requests,
        "incidents": len(app_incs),
        "ritms": ritms,
        "changes": len(changes),
        "changes_followed_by_incident": followed,
        "top_cause": top_cause,
        "availability_pct": availability_pct,
        "mttd_minutes": None,
        "mttr_minutes": mttr,
        "state": "ok" if has_data else "no_data",
        "reason": None if has_data else "No telemetry collected for this app yet",
    }


@router.get("")
@cached_view(60.0)
def get_management(
    request: Request,
    days: int = Query(default=30, ge=7, le=30),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)

    scope = request_scope(request)
    all_changes = [c for c in session.scalars(changes_between(start, end)).all() if scope.has_ci(c.ci)]
    all_alerts = [
        a for a in session.scalars(select(AlertRow).where(AlertRow.started_at >= start)).all()
        if scope.has_component(a.component_id)
    ]

    # Group once (was one pass over every alert per app). App-wide alerts (api_down, url_down)
    # carry the bare app id as component, so the app is the part before the first "/".
    alerts_by_app: dict[str, list[AlertRow]] = {}
    for a in all_alerts:
        alerts_by_app.setdefault(a.component_id.split("/", 1)[0], []).append(a)

    avail_by_app: dict[str, list[float]] = {}
    try:
        for item in scoped_range(metrics, "sentinel_component_status", start, end, 3600, scope):
            app_id = item.labels.get("sentinel_app")
            if not app_id:
                continue
            # sentinel_component_status: 0 healthy, 1 warning, 2 critical (no data is also written as 2),
            # 3 maintenance, 4 disabled.
            # Same rule as the scheduled report and SLOs: down only while critical (2); maintenance
            # is planned, so it counts as available; disabled time is left out.
            values = [val for _ts, val in item.points] if hasattr(item, "points") else [item.value]
            for val in values:
                if val == 4:
                    continue
                avail_by_app.setdefault(app_id, []).append(0.0 if val == 2 else 1.0)
    except StoreUnavailable:
        pass

    from sentinel.api.shared_infra import servicenow_client

    snow_incidents: list = []
    snow_ritms: list = []
    # Built from settings when the app has no client of its own (before, this read only
    # app.state.servicenow, which nothing sets, so ServiceNow tickets never showed here).
    with servicenow_client(request) as snow:
        if snow is not None:
            all_cis = [
                ci
                for app_file in store.current.apps.values()
                for ci in [app_file.snow_ci, *(c.snow_ci for c in app_file.components if c.snow_ci)]
                if ci
            ]
            try:
                snow_incidents = snow.incidents(all_cis, start, end)
            except Exception:  # noqa: BLE001
                snow_incidents = []
            try:
                snow_ritms = snow.requests(all_cis, start, end)
            except Exception:  # noqa: BLE001
                snow_ritms = []

    apps = []
    tickets: list[dict] = []
    for app_id, app_file in store.current.apps.items():
        app_cis = {app_file.snow_ci, *(c.snow_ci for c in app_file.components if c.snow_ci)}
        app_change_rows = [
            c for c in all_changes
            if c.ci in app_cis and c.planned_start and c.planned_start >= start
        ]
        app_ritm_rows = [c for c in app_change_rows if c.number.upper().startswith("RITM")]
        app_chg_rows = [c for c in app_change_rows if not c.number.upper().startswith("RITM")]
        app_snow_ritms = [r for r in snow_ritms if r.ci in app_cis]
        app_snow_incs = [i for i in snow_incidents if i.ci in app_cis]

        app_changes = [{"ci": c.ci, "at": c.planned_start} for c in app_chg_rows]
        app_alerts = alerts_by_app.get(app_id, [])
        app_incidents = [
            {
                "app": app_id,
                "ci": app_file.snow_ci,
                "started": a.started_at,
                "resolved": a.ended_at,
                "cause": a.component_id,
            }
            for a in app_alerts
        ] + [
            {
                "app": app_id,
                "ci": i.ci,
                "started": i.opened_at or start,
                "resolved": None,
                "cause": i.short_description or i.number,
            }
            for i in app_snow_incs
        ]

        for c in app_chg_rows:
            tickets.append({
                "app": app_id,
                "kind": "CHG",
                "number": c.number,
                "description": c.short_description,
                "issue_type": _classify_issue_type(c.short_description),
            })
        for r in app_ritm_rows:
            tickets.append({
                "app": app_id,
                "kind": "RITM",
                "number": r.number,
                "description": r.short_description,
                "issue_type": _classify_issue_type(r.short_description),
            })
        for r in app_snow_ritms:
            tickets.append({
                "app": app_id,
                "kind": "RITM",
                "number": r.number,
                "description": r.short_description,
                "issue_type": _classify_issue_type(r.short_description),
            })
        for a in app_alerts:
            desc = f"{a.rule_id} ({a.component_id})"
            tickets.append({
                "app": app_id,
                "kind": "INC",
                "number": a.id,
                "description": desc,
                "issue_type": _classify_issue_type(desc),
            })
        for i in app_snow_incs:
            desc = i.short_description or i.number
            tickets.append({
                "app": app_id,
                "kind": "INC",
                "number": i.number,
                "description": desc,
                "issue_type": _classify_issue_type(desc),
            })

        vals = avail_by_app.get(app_id)
        avail_pct = round(100.0 * sum(vals) / len(vals), 2) if vals else None
        apps.append(
            compute_management_summary(
                app_id,
                app_changes,
                app_incidents,
                requests=None,
                availability_pct=avail_pct,
                ritms=len(app_ritm_rows) + len(app_snow_ritms),
            )
        )

    return {"days": days, "apps": apps, "tickets": tickets}


@router.get("/missed")
@cached_view(60.0)
def get_missed(
    request: Request,
    days: int = Query(default=30, ge=1, le=180),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    """ServiceNow incidents on monitored CIs that SENTINEL had no problem for (daily check)."""
    from sentinel.correlate.missed import MissedDetectionRow
    from sentinel.demo.guard import hide_demo

    since = datetime.now(timezone.utc) - timedelta(days=days)
    scope = request_scope(request)
    rows = session.scalars(
        select(MissedDetectionRow).where(MissedDetectionRow.opened_at >= since).order_by(MissedDetectionRow.opened_at.desc())
    ).all()
    rows = [r for r in hide_demo(rows, lambda r: r.incident) if scope.has_ci(r.ci)]
    by_app: dict[str, int] = {}
    for r in rows:
        by_app[r.app or "shared"] = by_app.get(r.app or "shared", 0) + 1
    return {
        "days": days,
        "items": [
            {
                "incident": r.incident,
                "ci": r.ci,
                "app": r.app,
                "component": r.component,
                "opened_at": r.opened_at.isoformat().replace("+00:00", "Z"),
                "short_description": r.short_description,
            }
            for r in rows
        ],
        "by_app": by_app,
    }
