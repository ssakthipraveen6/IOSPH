from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from sentinel.envscope import request_scope
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.journeys.schedule import last_runs, screenshot
from sentinel.stores.metrics import MetricsClient, StoreUnavailable

router = APIRouter(prefix="/api/journeys", tags=["journeys"])


@router.get("/shot/{run_id}/{step_id}")
def get_journey_screenshot(
    run_id: str,
    step_id: str,
    request: Request,
    session: Session = Depends(get_session),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> Response:
    if "/" in run_id or "\\" in run_id or ".." in run_id or "/" in step_id or "\\" in step_id or ".." in step_id:
        raise HTTPException(status_code=400, detail="Invalid screenshot id")
    shots_dir = getattr(request.app.state.settings, "data_dir", Path("data")) / "journey-shots"
    target = shots_dir / run_id / f"{step_id}.png"
    if target.is_file():
        return Response(content=target.read_bytes(), media_type="image/png")
    png = screenshot(session, run_id, step_id)
    if png is None:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return Response(content=png, media_type="image/png")


@router.get("/{app_id}")
def get_journeys(
    app_id: str,
    request: Request,
    session: Session = Depends(get_session),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    """Last run of each golden journey of the app, with the failed step of each failed run."""
    scope = request_scope(request)

    def in_scope(comp: str | None) -> bool:
        # Journeys run against the app's own environment unless they name a component.
        return scope.has_component(comp) if comp else scope.has_home_app(app_id)

    runs: list[dict] = []
    failures: list[dict] = []
    for rec in last_runs(session, app_id):
        comp = f"{app_id}/{rec['component']}" if rec.get("component") else None
        if not in_scope(comp):
            continue
        runs.append({
            "journey": rec.get("journey"),
            "up": bool(rec.get("ok")),
            "at": rec.get("at"),
            "duration_ms": rec.get("duration_ms"),
            "steps": rec.get("steps") or [],
        })
        failed = rec.get("failed_step")
        if not rec.get("ok") and failed:
            failures.append({
                "journey": rec.get("journey"),
                "at": rec.get("at"),
                "run_id": rec.get("run_id"),
                "step_id": failed.get("id"),
                "step_name": failed.get("name"),
                "error": failed.get("error"),
                "has_screenshot": bool(rec.get("screenshot")),
            })

    # Results written by another runner (journey_up metric) that SENTINEL did not run itself.
    known = {r["journey"] for r in runs}
    metrics: MetricsClient = request.app.state.metrics
    try:
        for s in metrics.instant(f'journey_up{{sentinel_app="{app_id}"}}'):
            name = s.labels.get("journey") or s.labels.get("name") or "default"
            if name in known or not in_scope(s.labels.get("sentinel_component")):
                continue
            runs.append({"journey": name, "up": s.value >= 1.0, "at": s.at.isoformat().replace("+00:00", "Z"), "steps": []})
    except StoreUnavailable:
        pass
    return {"app": app_id, "runs": runs, "failures": failures}
