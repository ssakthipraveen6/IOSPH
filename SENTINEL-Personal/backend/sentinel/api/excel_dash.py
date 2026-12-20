"""API endpoints for per-app Excel dashboards."""
from __future__ import annotations

from pathlib import Path
import re
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.envscope import current_env, request_scopes
from sentinel.exceldash.reader import load_external_charts, load_visible_columns
from sentinel.exceldash.shape import SortChoice, build_chart_from_cache
from sentinel.exceldash.store import ExcelDashStore
from sentinel.switches import switches_for_request

router = APIRouter(prefix="/api/excel-dashboards", tags=["excel-dashboards"])
_APP_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _ensure_view_enabled(request: Request) -> None:
    sw = switches_for_request(request)
    if not sw.is_on("view", "excel-dashboards"):
        raise HTTPException(status_code=403, detail="excel-dashboards view is switched off")


def _app_own_env(inv_all, app_id: str, settings) -> str:
    app_file = inv_all.apps.get(app_id)
    if app_file and getattr(app_file, "env", None):
        return str(app_file.env)
    return str(getattr(settings, "inventory_default_env", None) or settings.environment)


def _visible_headers(headers: list[str], allowed: list[str]) -> list[str]:
    if not allowed:
        return list(headers)
    allowed_set = set(allowed)
    kept = [h for h in headers if h in allowed_set or h == "env"]
    return kept if kept else list(headers)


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
    max_upload_mb = int(getattr(request.app.state.settings, "excel_max_upload_mb", 500))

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
                "charts": [c.chart for c in entry.meta.charts] if entry.meta else [],
                "status": entry.status,
                "progress_rows": entry.progress_rows,
                "error": entry.error,
            }
        )

    resp: dict = {"apps": apps_out, "max_upload_mb": max_upload_mb}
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
        if entry.meta is not None:
            chart_count = len(entry.meta.charts)
            seen_fields: list[str] = []
            for s in entry.meta.sheets.values():
                row_count += s.row_count
                for h in _visible_headers(s.headers, allowed):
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
                "status": entry.status,
                "progress_rows": entry.progress_rows,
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
) -> JSONResponse:
    """Stream a per-app .xlsx workbook to disk and queue background Parquet conversion."""
    _ensure_view_enabled(request)
    safe_name = Path(filename or "").name
    lower_name = safe_name.lower()
    if not (lower_name.endswith(".xlsx") or lower_name.endswith(".csv")):
        raise HTTPException(status_code=400, detail="Only .xlsx and .csv files are supported")
    ext = ".csv" if lower_name.endswith(".csv") else ".xlsx"

    target_app = (app_id or Path(safe_name).stem).strip().lower()
    if not _APP_SLUG_RE.match(target_app):
        raise HTTPException(status_code=400, detail="Invalid app id or filename (use lowercase letters, digits, hyphens)")

    _scope, everything = request_scopes(request)
    if target_app not in everything.apps:
        raise HTTPException(status_code=404, detail=f"Unknown application '{target_app}'")

    max_upload_mb = int(getattr(request.app.state.settings, "excel_max_upload_mb", 500))
    max_bytes = max_upload_mb * 1024 * 1024
    raw_len = request.headers.get("content-length")
    if raw_len:
        try:
            if int(raw_len) > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"Excel file is over {max_upload_mb} MB (setting excel_max_upload_mb)",
                )
        except ValueError:
            pass

    store: ExcelDashStore = request.app.state.excel_dash
    store.directory.mkdir(parents=True, exist_ok=True)
    tmp_path = store.directory / f".tmp-{target_app}-{uuid.uuid4().hex}{ext}"
    uploading_path = store.directory / f"{target_app}{ext}.uploading"
    dest_path = store.directory / f"{target_app}{ext}"

    total_bytes = 0
    moved = False
    try:
        with tmp_path.open("wb") as fh:
            async for chunk in request.stream():
                if not chunk:
                    continue
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Excel file is over {max_upload_mb} MB (setting excel_max_upload_mb)",
                    )
                fh.write(chunk)

        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")

        tmp_path.replace(uploading_path)
        moved = True
    finally:
        if not moved:
            tmp_path.unlink(missing_ok=True)

    store.enqueue_upload(target_app, uploading_path, dest_path)
    record(
        session,
        user.username,
        "excel_dashboard.upload",
        target_app,
        {"bytes": total_bytes, "filename": safe_name},
    )
    return JSONResponse(
        status_code=202,
        content={"ok": True, "app": target_app, "status": "processing"},
    )


@router.get("/{app_id}/status")
def get_excel_dashboard_status(
    app_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    _ensure_view_enabled(request)
    scope, everything = request_scopes(request)
    store: ExcelDashStore = request.app.state.excel_dash
    entries = store.scan(set(everything.apps))

    if app_id not in everything.apps:
        raise HTTPException(status_code=404, detail="no dashboard file for this app")
    if not scope.has_app(app_id):
        raise HTTPException(
            status_code=404,
            detail="belongs to the other environment; switch PROD/STG in the header to see it",
        )
    status_info = store.get_status(app_id)
    if status_info is None or app_id not in entries:
        raise HTTPException(status_code=404, detail="no dashboard file for this app")
    return status_info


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

    if entry.meta is not None:
        warnings.extend(entry.meta.warnings)
        allowed_cols = load_visible_columns(app_id=app_id)
        ext_charts = load_external_charts(app_id, set(entry.meta.sheets), warnings=warnings)
        active_charts = ext_charts if ext_charts else entry.meta.charts
        for spec in active_charts:
            sheet_meta = entry.meta.sheets.get(spec.sheet)
            if sheet_meta is None:
                continue
            vis_headers = _visible_headers(sheet_meta.headers, allowed_cols)
            if chart is not None:
                apply_choice = SortChoice(by=sort_by, dir=sort_dir, top_n=top_n) if chart == spec.chart else SortChoice()
            elif sort_by and sort_by not in vis_headers:
                apply_choice = SortChoice()
            else:
                apply_choice = SortChoice(by=sort_by, dir=sort_dir, top_n=top_n)
            charts_out.append(
                build_chart_from_cache(
                    spec,
                    sheet_meta,
                    entry.cache_dir,
                    allowed_cols,
                    apply_choice,
                    env=env,
                    app_env=app_env,
                    built_at=entry.meta.built_at,
                )
            )

    return {
        "app": app_id,
        "status": entry.status,
        "progress_rows": entry.progress_rows,
        "updated_at": entry.updated_at.isoformat().replace("+00:00", "Z") if entry.updated_at else None,
        "error": entry.error,
        "warnings": warnings,
        "charts": charts_out,
    }
