from datetime import datetime, timedelta, timezone
from html import escape

from fastapi import Request, APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import case, or_, select
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.envscope import request_scope
from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.correlate.engine import ProblemRow
from sentinel.db import get_session

router = APIRouter(prefix="/api/problems", tags=["problems"])


def problem_priority(affected_apps: list[str] | None) -> str:
    """P1 when a problem hits more than one app, else P2 (the Home tile and Problems filter use this)."""
    return "P1" if len(affected_apps or []) > 1 else "P2"


class VerdictBody(BaseModel):
    verdict: Literal["confirmed", "rejected"]
    # With "rejected": what really caused the problem (a component, server, VIP, NAS or shared item).
    actual_root: str | None = Field(default=None, max_length=300)


@router.get("")
@cached_view(10.0)
def list_problems(
    request: Request,
    days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=200, ge=1, le=1000),
    cursor: int = Query(default=0, ge=0),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    scope = request_scope(request)
    # Open problems always come first, then newest first.
    since = datetime.now(timezone.utc) - timedelta(days=days)
    stmt = (
        select(ProblemRow)
        .where(or_(ProblemRow.status == "open", ProblemRow.started_at >= since))
        .order_by(case((ProblemRow.status == "open", 0), else_=1), ProblemRow.started_at.desc())
    )
    rows = [p for p in session.scalars(stmt).all() if scope.has_problem(p.root, p.affected_components)]
    page = rows[cursor : cursor + limit]
    next_cursor = cursor + limit if (cursor + limit) < len(rows) else None
    return {
        "problems": [
            {
                "id": p.id,
                "status": p.status,
                "root": p.root,
                "layer": p.layer,
                "confidence": p.confidence,
                "candidates": p.candidates,
                "affected_components": p.affected_components,
                "affected_apps": p.affected_apps,
                "priority": problem_priority(p.affected_apps),
                "at_risk_apps": p.at_risk_apps,
                "started_at": p.started_at.isoformat().replace("+00:00", "Z"),
                "likely_change": p.likely_change,
                "folded_alerts": p.folded_alerts,
                "verdict": p.verdict,
                "actual_root": p.actual_root,
            }
            for p in page
        ],
        "next_cursor": next_cursor,
    }


@router.post("/{prob_id}/verdict")
def set_verdict(
    prob_id: str,
    body: VerdictBody,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    row = session.get(ProblemRow, prob_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Problem not found")
    before = {"verdict": row.verdict, "actual_root": row.actual_root}
    row.verdict = body.verdict
    row.actual_root = (body.actual_root or "").strip() or None if body.verdict == "rejected" else None
    after = {"verdict": row.verdict, "actual_root": row.actual_root}
    session.commit()
    record(
        session,
        user.username,
        "problem.verdict",
        prob_id,
        {"verdict": body.verdict, "actual_root": row.actual_root},
        before=before,
        after=after,
    )
    return {"id": prob_id, "verdict": row.verdict, "actual_root": row.actual_root}


@router.get("/{prob_id}/evidence")
def get_evidence(
    request: Request,
    prob_id: str,
    format: str = Query(default="html"),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
):
    row = session.get(ProblemRow, prob_id)
    if row is None or not request_scope(request).has_problem(row.root, row.affected_components):
        raise HTTPException(status_code=404, detail="Problem not found")
    # Names come from inventory files and alerts, so escape them: the UI shows this HTML inline.
    html = (
        f"<html><body><h1>Problem {escape(row.id)}</h1>"
        f"<p>Root: {escape(row.root)} ({escape(row.layer)}), confidence {row.confidence:.2f}</p>"
        f"<p>Affected: {escape(', '.join(row.affected_components or []))}</p>"
        f"</body></html>"
    )
    if format == "pdf":
        return Response(content=html.encode("utf-8"), media_type="application/pdf")
    return HTMLResponse(content=html)


SIMILAR_LOOKBACK = 500


@router.get("/{prob_id}/similar")
def get_similar(
    request: Request,
    prob_id: str,
    k: int = Query(default=3, ge=1, le=10),
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    """Past closed problems most like this one: same component or layer, matching alerts, similar symptoms."""
    from sentinel.correlate.engine import Problem
    from sentinel.history.similar import HistoryIncident, similar

    row = session.get(ProblemRow, prob_id)
    scope = request_scope(request)
    if row is None or not scope.has_problem(row.root, row.affected_components):
        raise HTTPException(status_code=404, detail="Problem not found")
    past = [
        r
        for r in session.scalars(
            select(ProblemRow)
            .where(ProblemRow.id != prob_id, ProblemRow.status != "open")
            .order_by(ProblemRow.started_at.desc())
            .limit(SIMILAR_LOOKBACK)
        ).all()
        if scope.has_problem(r.root, r.affected_components)
    ]
    by_id = {r.id: r for r in past}

    def _symptoms(r: ProblemRow) -> str:
        return " ".join([r.root, r.layer, *(r.alerts or []), *(r.affected_components or []), r.likely_change or ""])

    problem = Problem(
        id=row.id, status="open", root=row.root, layer=row.layer, confidence=row.confidence, candidates=[],
        affected_components=row.affected_components or [], affected_apps=row.affected_apps or [], at_risk_apps=[],
        started_at=row.started_at, likely_change=row.likely_change, alerts=row.alerts or [], folded_alerts=row.folded_alerts,
    )
    history = [
        HistoryIncident(number=r.id, root_component=r.root, layer=r.layer, symptom_text=_symptoms(r),
                        fix=r.verdict or "", duration_min=0, alert_rules=list(r.alerts or []))
        for r in past
    ]
    matches = similar(problem, history, k=k, symptoms=_symptoms(row))
    return {
        "items": [
            {
                "id": m.incident.number,
                "root": m.incident.root_component,
                "layer": m.incident.layer,
                "started_at": by_id[m.incident.number].started_at.isoformat().replace("+00:00", "Z"),
                "likely_change": by_id[m.incident.number].likely_change,
                "verdict": by_id[m.incident.number].verdict,
                "score": m.score,
                "why": m.why,
            }
            for m in matches
        ]
    }


@router.get("/{prob_id}/pir")
def export_problem_pir(
    prob_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    """Generate a structured Markdown Post-Incident Review draft for a problem (Step 8 / D4)."""
    row = session.get(ProblemRow, prob_id)
    scope = request_scope(request)
    if row is None or not scope.has_problem(row.root, row.affected_components):
        raise HTTPException(status_code=404, detail="Problem not found")

    started = row.started_at.isoformat().replace("+00:00", "Z") if row.started_at else "unknown"
    apps = ", ".join(row.affected_apps or []) or "none"
    comps = ", ".join(row.affected_components or []) or "none"
    md = "\n".join(
        [
            f"# Post-Incident Review: {row.root}",
            "",
            f"- **Problem ID:** `{row.id}`",
            f"- **Status:** {row.status}",
            f"- **Layer:** {row.layer}",
            f"- **Started:** {started}",
            f"- **Confidence:** {row.confidence}",
            f"- **Affected Apps:** {apps}",
            f"- **Affected Components:** {comps}",
            f"- **Likely Change:** {row.likely_change or 'None correlated'}",
            f"- **Verdict:** {row.verdict or 'Pending'}",
            "",
            "## Root Cause & Evidence",
            *(f"- `{c.get('component_id')}` (score {c.get('score')}): {', '.join(c.get('reasons', []))}" for c in (row.candidates or [])),
            "",
            "## Follow-up Actions",
            "- [ ] Confirm root cause and update runbook/alert thresholds if needed.",
        ]
    )
    return {"id": row.id, "markdown": md}
