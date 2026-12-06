"""API endpoints for per-app Excel dashboards."""
from __future__ import annotations

from pathlib import Path
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.envscope import current_env, request_scopes
from sentinel.exceldash.reader import WorkbookError, filter_sheet_columns, load_visible_columns, read_workbook
from sentinel.exceldash.shape import SortChoice, build_chart
from sentinel.exceldash.store import ExcelDashStore
from sentinel.switches import switches_for_request

router = APIRouter(prefix="/api/excel-dashboards", tags=["excel-dashboards"])
_APP_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024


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
@cached_view(10.0)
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


@router.get("/stats")
def get_excel_stats(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    """Aggregate summary statistics across all uploaded per-app Excel dashboards."""
    _ensure_view_enabled(request)
    scope, everything = request_scopes(request)
    inv_all = request.app.state.inventory_store.everything
    store: ExcelDashStore = request.app.state.excel_dash
    entries = store.scan(set(everything.apps))
    default_cols = load_visible_columns()

    apps_stats: list[dict] = []
    total_charts = 0
    total_rows = 0
    for app_id in sorted(entries):
        if not scope.has_app(app_id):
            continue
        entry = entries[app_id]
        app_file = inv_all.apps.get(app_id)
        allowed = load_visible_columns(app_id=app_id)
        fields: list[str] = []
        row_count = 0
        chart_count = 0
        if entry.workbook is not None:
            chart_count = len(entry.workbook.charts)
            seen_fields: list[str] = []
            for s in entry.workbook.sheets.values():
                fs = filter_sheet_columns(s, allowed)
                row_count += len(fs.rows)
                for h in fs.headers:
                    if h not in seen_fields and h != "env":
                        seen_fields.append(h)
            fields = seen_fields
        total_charts += chart_count
        total_rows += row_count
        apps_stats.append(
            {
                "app": app_id,
                "name": app_file.name if app_file else app_id,
                "updated_at": entry.updated_at.isoformat().replace("+00:00", "Z") if entry.updated_at else None,
                "chart_count": chart_count,
                "row_count": row_count,
                "fields": fields,
                "error": entry.error,
            }
        )

    return {
        "total_apps": len(apps_stats),
        "total_charts": total_charts,
        "total_rows": total_rows,
        "visible_columns": default_cols,
        "apps": apps_stats,
    }


@router.post("/upload")
async def upload_excel_dashboard(
    request: Request,
    filename: str = Query(...),
    app_id: str | None = Query(default=None),
    user: SessionUser = Depends(require_role(Role.admin)),
    session: Session = Depends(get_session),
) -> dict:
    """Upload a per-app .xlsx workbook to the Excel dashboards directory."""
    _ensure_view_enabled(request)
    safe_name = Path(filename or "").name
    if not safe_name.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Only .xlsx Excel workbooks are supported")

    target_app = (app_id or Path(safe_name).stem).strip().lower()
    if not _APP_SLUG_RE.match(target_app):
        raise HTTPException(status_code=400, detail="Invalid app id or filename (use lowercase letters, digits, hyphens)")

    _scope, everything = request_scopes(request)
    if target_app not in everything.apps:
        raise HTTPException(status_code=404, detail=f"Unknown application '{target_app}'")

    raw = await request.body()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if len(raw) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Excel file exceeds 10 MB limit")

    store: ExcelDashStore = request.app.state.excel_dash
    store.directory.mkdir(parents=True, exist_ok=True)
    tmp_path = store.directory / f".tmp-{target_app}.xlsx"
    dest_path = store.directory / f"{target_app}.xlsx"
    tmp_path.write_bytes(raw)
    try:
        wb = read_workbook(tmp_path)
    except WorkbookError as exc:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Invalid Excel workbook: {exc}") from exc

    tmp_path.replace(dest_path)
    store.scan(set(everything.apps))
    record(session, user.username, "excel_dashboard.upload", target_app, {"charts": len(wb.charts), "filename": filename})
    return {
        "ok": True,
        "app": target_app,
        "charts": len(wb.charts),
        "rows": sum(len(s.rows) for s in wb.sheets.values()),
    }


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
        allowed_cols = load_visible_columns(app_id=app_id)
        for spec in entry.workbook.charts:
            raw_sheet = entry.workbook.sheets.get(spec.sheet)
            if raw_sheet is None:
                continue
            sheet = filter_sheet_columns(raw_sheet, allowed_cols)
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
