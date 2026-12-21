from datetime import datetime, timedelta, timezone
import json
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.envscope import request_scope, scoped_instant
from sentinel.ai.ask import ask
from sentinel.ai.client import AiClient, AiUnavailable
from sentinel.ai.redact import redact
from sentinel.alerts.engine import AlertRow
from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.itsm.models import changes_between
from sentinel.stores.logs import LogQuery
from sentinel.stores.metrics import StoreUnavailable

router = APIRouter(prefix="/api/ask", tags=["ask"])


class AskBody(BaseModel):
    question: str


def _build_tools(request: Request, session: Session) -> dict:
    inv = request.app.state.inventory_store.current
    metrics = request.app.state.metrics
    log_store = request.app.state.log_store
    now = datetime.now(timezone.utc)
    # Everything the AI sees is limited to the environment chosen with the PROD/STG toggle.
    scope = request_scope(request)

    def list_apps() -> list[dict]:
        return [{"app": a.app, "name": a.name, "owner_group": a.owner_group} for a in inv.apps.values()]

    def app_health(app_id: str) -> list[dict]:
        try:
            samples = scoped_instant(metrics, f'sentinel_component_status{{sentinel_app="{app_id}"}}', scope)
            return [{"labels": s.labels, "value": s.value} for s in samples]
        except StoreUnavailable:
            return []

    def query_metric(expr: str) -> list[dict]:
        try:
            return [{"labels": s.labels, "value": s.value} for s in scoped_instant(metrics, expr, scope)]
        except StoreUnavailable:
            return []

    def search_logs(text: str = "", min_level: str | None = None, app: str | None = None) -> list[dict]:
        try:
            lines = log_store.search(
                LogQuery(
                    start=now - timedelta(hours=1),
                    end=now,
                    app=app,
                    min_level=min_level,
                    text=text or None,
                    limit=20,
                    components=sorted(scope.components),
                )
            )
            return [{"at": l.at.isoformat(), "app": l.app, "level": l.level, "message": l.message} for l in lines]
        except StoreUnavailable:
            return []

    def list_problems() -> list[dict]:
        rows = [
            r for r in session.scalars(select(AlertRow).where(AlertRow.ended_at.is_(None))).all()
            if scope.has_component(r.component_id)
        ]
        return [
            {"id": r.id, "rule_id": r.rule_id, "component_id": r.component_id, "severity": r.severity}
            for r in rows
        ]

    def list_changes() -> list[dict]:
        window = changes_between(now - timedelta(days=30), now + timedelta(days=30))
        rows = [r for r in session.scalars(window).all() if scope.has_ci(r.ci)]
        return [{"number": r.number, "ci": r.ci, "short_description": r.short_description, "state": r.state} for r in rows]

    def forecast_disks() -> list[dict]:
        try:
            return [{"labels": s.labels, "value": s.value} for s in scoped_instant(metrics, "nas_used_bytes", scope)]
        except StoreUnavailable:
            return []

    return {
        "list_apps": list_apps,
        "app_health": app_health,
        "query_metric": query_metric,
        "search_logs": search_logs,
        "list_problems": list_problems,
        "list_changes": list_changes,
        "forecast_disks": forecast_disks,
    }


@router.post("")
def post_ask(
    body: AskBody,
    request: Request,
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    ai: AiClient = request.app.state.ai_client
    tools = _build_tools(request, session)
    inv = request.app.state.inventory_store.current
    hostnames = [h for c in inv.components.values() for h in c.hosts]

    def model_fn(messages: list[dict]) -> dict:
        raw = ai.complete_messages(
            purpose="ask",
            user=user.username,
            messages=messages,
            session=session,
            hostnames=hostnames,
        )
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        return {"text": raw}

    try:
        ans = ask(
            body.question,
            user.username,
            tools=tools,
            model_fn=model_fn if ai.base_url else None,
        )
    except AiUnavailable:
        return {"label": "AI suggestion", "text": "AI unavailable, try again", "sources": []}

    record(
        session,
        user.username,
        "ai.ask.answer",
        ai.model,
        {"text": redact(ans.text, hostnames=hostnames), "sources": ans.sources},
    )
    return {"label": "AI suggestion", "text": ans.text, "sources": ans.sources}
