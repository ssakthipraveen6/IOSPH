import uuid
from fastapi import APIRouter, Depends, Request
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.envscope import request_scope
from sentinel.alerts.rules import AlertRuleRow
from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


class AlertRuleBody(BaseModel):
    name: str = Field(min_length=3)
    kind: Literal["threshold", "absence", "log"]
    query: str = Field(min_length=1)
    op: Literal[">", ">=", "<", "<="] = ">"
    threshold: float = 0
    for_s: int = Field(default=300, ge=0)
    severity: Literal["warning", "critical"] = "warning"
    scope: dict[str, str] = {}
    notify: list[str] = []
    all_of: list[str] = []


@router.get("/rules")
def list_rules(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    from sentinel.demo.guard import hide_demo
    from sentinel.jobs.registry import builtin_alert_rules
    from sentinel.switches import switches_for_request

    scope = request_scope(request)
    rows = hide_demo(
        [r for r in session.scalars(select(AlertRuleRow)).all() if scope.has_rule_scope(r.scope)],
        lambda r: r.id,
    )
    builtin = builtin_alert_rules(request.app.state.inventory_store.current, switches_for_request(request))
    return {
        "builtin": [
            {
                "id": r.id,
                "name": r.name,
                "kind": r.kind,
                "query": r.query,
                "op": r.op,
                "threshold": r.threshold,
                "for_s": r.for_s,
                "severity": r.severity,
                "scope": r.scope,
            }
            for r in sorted(builtin.values(), key=lambda r: r.id)
        ],
        "rules": [
            {
                "id": r.id,
                "name": r.name,
                "kind": r.kind,
                "query": r.query,
                "op": r.op,
                "threshold": r.threshold,
                "for_s": r.for_s,
                "severity": r.severity,
                "scope": r.scope,
                "notify": r.notify,
                "all_of": r.all_of,
            }
            for r in rows
        ]
    }


@router.post("/rules")
def create_rule(
    body: AlertRuleBody,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    row = AlertRuleRow(
        id=str(uuid.uuid4()),
        name=body.name,
        kind=body.kind,
        query=body.query,
        op=body.op,
        threshold=body.threshold,
        for_s=body.for_s,
        severity=body.severity,
        scope=body.scope,
        notify=body.notify,
        all_of=body.all_of,
    )
    session.add(row)
    session.commit()
    record(session, user.username, "alert_rule.create", row.id, {"name": row.name})
    return {"id": row.id, "name": row.name}
