from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from sentinel.envscope import request_scope, scoped_instant
from sentinel.ai.client import AiClient, AiUnavailable
from sentinel.ai.prompts import EXPLAIN_SYSTEM_PROMPT
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.correlate.engine import ProblemRow
from sentinel.db import get_session
from sentinel.itsm.models import ChangeRow, changes_between
from sentinel.stores.logs import LogQuery
from sentinel.stores.metrics import StoreUnavailable

router = APIRouter(prefix="/api/explain", tags=["explain"])


class ExplainBody(BaseModel):
    kind: str
    id: str


def _build_evidence(body: ExplainBody, request: Request, session: Session) -> str:
    parts = [f"Entity kind={body.kind}, id={body.id}"]
    now = datetime.now(timezone.utc)
    inv = request.app.state.inventory_store.current
    metrics = request.app.state.metrics
    log_store = request.app.state.log_store
    scope = request_scope(request)

    if body.kind == "problem":
        prob = session.get(ProblemRow, body.id)
        if prob is not None and scope.has_problem(prob.root, prob.affected_components):
            parts.append(f"Problem root: {prob.root} (layer={prob.layer}, confidence={prob.confidence})")
            parts.append(f"Candidates: {prob.candidates}")
    else:
        metric_query = "up"
        if body.kind == "component":
            metric_query = f'sentinel_component_status{{sentinel_component="{body.id}"}}'
        elif body.kind == "app":
            metric_query = f'sentinel_component_status{{sentinel_app="{body.id}"}}'
        elif body.kind == "host":
            metric_query = f'system_cpu_utilization{{host_name="{body.id}"}}'

        try:
            samples = scoped_instant(metrics, metric_query, scope)
            if samples:
                parts.append("Recent metrics:\n" + "\n".join(f"{s.labels}: {s.value}" for s in samples[:10]))
        except StoreUnavailable:
            parts.append("Recent metrics: unavailable")

        try:
            if body.kind == "component":
                logs = log_store.search(
                    LogQuery(start=now - timedelta(minutes=30), end=now, component=body.id, min_level="WARN", limit=20)
                )
            elif body.kind == "host":
                logs = log_store.search(
                    LogQuery(start=now - timedelta(minutes=30), end=now, host=body.id, min_level="WARN", limit=20)
                )
            elif body.kind == "app":
                app_file = inv.apps.get(body.id)
                logs = []
                if app_file:
                    for comp in app_file.components:
                        logs.extend(
                            log_store.search(
                                LogQuery(
                                    start=now - timedelta(minutes=30),
                                    end=now,
                                    component=f"{body.id}/{comp.id}",
                                    min_level="WARN",
                                    limit=5,
                                )
                            )
                        )
                else:
                    logs = log_store.search(
                        LogQuery(start=now - timedelta(minutes=30), end=now, app=body.id, min_level="WARN", limit=20)
                    )
            else:
                logs = []
            if logs:
                parts.append("Recent error logs:\n" + "\n".join(f"[{l.level}] {l.message}" for l in logs))
        except StoreUnavailable:
            parts.append("Recent error logs: unavailable")

    # Changes from the last 7 days and the next day, newest first.
    recent = changes_between(now - timedelta(days=7), now + timedelta(days=1)).order_by(
        ChangeRow.planned_start.desc()
    )
    changes = [c for c in session.scalars(recent).all() if scope.has_ci(c.ci)]
    if changes:
        parts.append(
            "Recent changes:\n"
            + "\n".join(f"{c.number} ({c.ci}): {c.short_description} [{c.state}]" for c in changes[:10])
        )
    return "\n\n".join(parts)


@router.post("")
def explain(
    body: ExplainBody,
    request: Request,
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
):
    ai: AiClient = request.app.state.ai_client
    ctx = _build_evidence(body, request, session)
    try:
        ans = ai.complete(
            purpose="explain",
            user=user.username,
            system=EXPLAIN_SYSTEM_PROMPT,
            context=ctx,
            question=f"Explain {body.kind} {body.id}",
            session=session,
        )
    except AiUnavailable:
        return JSONResponse(status_code=503, content={"error": "AI unavailable, try again"})
    return {"label": "AI suggestion", "text": ans.text, "model": ans.model, "ms": ans.ms}
