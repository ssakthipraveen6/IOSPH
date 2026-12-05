"""API endpoints for per-app Excel dashboards."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.envscope import current_env, request_scopes
from sentinel.exceldash.shape import SortChoice, build_chart
from sentinel.exceldash.store import ExcelDashStore
from sentinel.switches import switches_for_request

router = APIRouter(prefix="/api/excel-dashboards", tags=["excel-dashboards"])


def _ensure_view_enabled(request: Request) -> None:
    sw = switches_for_request(request)
    if not sw.is_on("view", "excel-dashboards"):
        raise HTTPException(status_code=403, detail="excel-dashboards view is switched off")


def _app_own_env(inv_all, app_id: str, settings) -> str:
    app_file = inv_all.apps.get(app_id)
    if app_file and getattr(app_file, "env", None):
        return str(app_file.env)
    return str(getattr(settings, "inventory_default_env", None) or settings.environment)


@router.get("")
def list_excel_dashboards(
    request: Request,
    user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    _ensure_view_enabled(request)
    scope, everything = request_scopes(request)
    inv_all = request.app.state.inventory_store.everything
    store: ExcelDashStore = request.app.state.excel_dash
    entries = store.scan(set(everything.apps))

    apps_out: list[dict] = []
    for app_id in sorted(entries):
        if not scope.has_app(app_id):
            continue
        entry = entries[app_id]
        app_file = inv_all.apps.get(app_id)
        apps_out.append(
            {
                "app": app_id,
                "name": app_file.name if app_file else app_id,
                "updated_at": entry.updated_at.isoformat().replace("+00:00", "Z") if entry.updated_at else None,
                "charts": [c.chart for c in entry.workbook.charts] if entry.workbook else [],
                "error": entry.error,
            }
        )

    resp: dict = {"apps": apps_out}
    if user.role == Role.admin:
        resp["unknown_files"] = store.unknown_files
    return resp


@router.get("/{app_id}")
def get_excel_dashboard(
    app_id: str,
    request: Request,
    sort_by: str | None = Query(default=None),
    sort_dir: Literal["asc", "desc"] | None = Query(default=None),
    top_n: int | None = Query(default=None, ge=1, le=500),
    chart: str | None = Query(default=None),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    _ensure_view_enabled(request)
    scope, everything = request_scopes(request)
    inv_all = request.app.state.inventory_store.everything
    store: ExcelDashStore = request.app.state.excel_dash
    entries = store.scan(set(everything.apps))

    if app_id not in everything.apps:
        raise HTTPException(status_code=404, detail="no dashboard file for this app")
    if not scope.has_app(app_id):
        raise HTTPException(
            status_code=404,
            detail="belongs to the other environment; switch PROD/STG in the header to see it",
        )
    entry = entries.get(app_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="no dashboard file for this app")

    env = current_env.get()
    app_env = _app_own_env(inv_all, app_id, request.app.state.settings)
    warnings: list[str] = []
    charts_out: list[dict] = []

    if entry.workbook is not None:
        warnings.extend(entry.workbook.warnings)
        for spec in entry.workbook.charts:
            sheet = entry.workbook.sheets.get(spec.sheet)
            if sheet is None:
                continue
            if chart is not None:
                # A card's own sort menu: only that card changes.
                apply_choice = SortChoice(by=sort_by, dir=sort_dir, top_n=top_n) if chart == spec.chart else SortChoice()
            elif sort_by and sort_by not in sheet.headers:
                # Page-level sort on a column this chart does not have: the chart keeps its own sort.
                apply_choice = SortChoice()
            else:
                apply_choice = SortChoice(by=sort_by, dir=sort_dir, top_n=top_n)
            charts_out.append(build_chart(spec, sheet, apply_choice, env=env, app_env=app_env))

    return {
        "app": app_id,
        "updated_at": entry.updated_at.isoformat().replace("+00:00", "Z") if entry.updated_at else None,
        "error": entry.error,
        "warnings": warnings,
        "charts": charts_out,
    }
