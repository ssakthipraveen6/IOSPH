from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import or_
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.envscope import request_scope
from sentinel.api.topology import _fetch_states
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.changes_store import list_recent_host_changes
from sentinel.db import get_session
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import changes_between
from sentinel.maintenance import MaintenanceWindowRow
from sentinel.stores.metrics import MetricsClient

router = APIRouter(prefix="/api/changes", tags=["changes"])


@router.get("")
@cached_view(10.0)
def list_changes(
    request: Request,
    app: str | None = None,
    component: str | None = None,
    host: str | None = None,
    days_back: int = Query(default=90, ge=1, le=365),
    days_ahead: int = Query(default=90, ge=0, le=365),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    now = datetime.now(timezone.utc)
    states = _fetch_states(metrics, now)
    since, until = now - timedelta(days=days_back), now + timedelta(days=days_ahead)

    ci_to_comp: dict[str, list[str]] = {}
    for cid, comp in store.current.components.items():
        if comp.snow_ci:
            ci_to_comp.setdefault(comp.snow_ci, []).append(cid)

    scope = request_scope(request)
    rows = [c for c in session.scalars(changes_between(since, until)).all() if scope.has_ci(c.ci)]
    out = []
    timeline: list[dict] = []
    for chg in rows:
        cids = ci_to_comp.get(chg.ci, [])
        if app and not any(c.startswith(f"{app}/") for c in cids):
            continue
        if component and component not in cids:
            continue
        risky = any(
            states.get(cid) is not None and states[cid].status in ("warning", "critical")
            for cid in cids
        )
        at_dt = chg.closed_at or chg.actual_start or chg.planned_start
        entry = {
            "number": chg.number,
            "ci": chg.ci,
            "short_description": chg.short_description,
            "state": chg.state,
            "planned_start": chg.planned_start.isoformat().replace("+00:00", "Z") if chg.planned_start else None,
            "planned_end": chg.planned_end.isoformat().replace("+00:00", "Z") if chg.planned_end else None,
            "closed_at": chg.closed_at.isoformat().replace("+00:00", "Z") if chg.closed_at else None,
            "risky": risky,
            "linked_problems": [],
        }
        out.append(entry)
        if at_dt:
            timeline.append(
                {
                    "source": "servicenow",
                    "at": at_dt.isoformat().replace("+00:00", "Z"),
                    "app": cids[0].split("/", 1)[0] if cids else None,
                    "component": cids[0] if cids else None,
                    "host": None,
                    "summary": f"{chg.number}: {chg.short_description} ({chg.state})",
                }
            )

    mw_stmt = select(MaintenanceWindowRow).where(
        MaintenanceWindowRow.start <= until,
        or_(MaintenanceWindowRow.end.is_(None), MaintenanceWindowRow.end >= since),
    )
    for mw in session.scalars(mw_stmt).all():
        if not scope.has_maintenance(mw.scope):
            continue
        mw_app = (mw.scope or {}).get("app")
        mw_comp = (mw.scope or {}).get("component")
        if app and mw_app != app and not (mw_comp and str(mw_comp).startswith(f"{app}/")):
            continue
        if component and mw_comp != component:
            continue
        timeline.append(
            {
                "source": "maintenance",
                "at": mw.start.isoformat().replace("+00:00", "Z"),
                "app": mw_app,
                "component": mw_comp,
                "host": None,
                "summary": f"Maintenance: {mw.reason}",
            }
        )

    for hc in list_recent_host_changes(session):
        if not (scope.has_host(hc.host) or scope.has_component(hc.component)):
            continue
        if app and hc.app != app:
            continue
        if component and hc.component != component:
            continue
        if host and hc.host != host:
            continue
        timeline.append(
            {
                "source": "host_file",
                "at": hc.at.isoformat().replace("+00:00", "Z"),
                "app": hc.app,
                "component": hc.component,
                "host": hc.host,
                "summary": f"{hc.host}: {hc.path} ({hc.change})",
            }
        )

    timeline.sort(key=lambda item: item["at"], reverse=True)
    return {"changes": out, "timeline": timeline}


@router.get("/{number}/impact")
def get_change_impact(
    number: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    """Compare +-60m metrics and new log templates around a ServiceNow change (Plan 16 B4)."""
    from sentinel.itsm.models import ChangeRow
    from sentinel.predict.store import LogPatternRow
    from sentinel.stores.metrics import StoreUnavailable

    chg = session.get(ChangeRow, number)
    if chg is None:
        raise HTTPException(status_code=404, detail="Change not found")
    at = chg.actual_start or chg.planned_start or datetime.now(timezone.utc)
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics

    apps = sorted({cid.split("/", 1)[0] for cid, comp in store.current.components.items() if comp.snow_ci == chg.ci})
    app_id = apps[0] if apps else None

    def _avg(expr: str, start: datetime, end: datetime) -> float | None:
        try:
            series = metrics.range(expr, start, end, 300)
            pts = [v for s in series for _, v in s.points]
            return round(sum(pts) / len(pts), 2) if pts else None
        except StoreUnavailable:
            return None

    before_start, after_end = at - timedelta(minutes=60), at + timedelta(minutes=60)
    err_before = _avg(f'avg(avi_vs_error_pct{{sentinel_app="{app_id}"}})' if app_id else "avg(avi_vs_error_pct)", before_start, at)
    err_after = _avg(f'avg(avi_vs_error_pct{{sentinel_app="{app_id}"}})' if app_id else "avg(avi_vs_error_pct)", at, after_end)
    lat_before = _avg(f'avg(avi_vs_response_ms{{sentinel_app="{app_id}"}})' if app_id else "avg(avi_vs_response_ms)", before_start, at)
    lat_after = _avg(f'avg(avi_vs_response_ms{{sentinel_app="{app_id}"}})' if app_id else "avg(avi_vs_response_ms)", at, after_end)
    cpu_before = _avg(f'avg(system_cpu_utilization_ratio{{sentinel_app="{app_id}",state!="idle"}})' if app_id else 'avg(system_cpu_utilization_ratio{state!="idle"})', before_start, at)
    cpu_after = _avg(f'avg(system_cpu_utilization_ratio{{sentinel_app="{app_id}",state!="idle"}})' if app_id else 'avg(system_cpu_utilization_ratio{state!="idle"})', at, after_end)

    pat_q = select(LogPatternRow).where(LogPatternRow.first_seen >= at, LogPatternRow.first_seen <= after_end)
    if app_id:
        pat_q = pat_q.where(LogPatternRow.app == app_id)
    new_templates = [
        {"app": p.app, "template": p.template, "count_10m": p.count_10m, "flag": p.flag}
        for p in session.scalars(pat_q.limit(10)).all()
    ]

    return {
        "number": chg.number,
        "app": app_id,
        "at": at.isoformat().replace("+00:00", "Z"),
        "before": {"error_pct": err_before, "p95_ms": lat_before, "cpu_ratio": cpu_before},
        "after": {"error_pct": err_after, "p95_ms": lat_after, "cpu_ratio": cpu_after},
        "new_log_templates": new_templates,
    }
