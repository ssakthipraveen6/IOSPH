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


def _serialize_rule(r: AlertRuleRow) -> dict:
    return {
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
    builtin = builtin_alert_rules(request.app.state.inventory_store.current, switches_for_request(request), request.app.state.settings)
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
        "rules": [_serialize_rule(r) for r in rows]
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
    record(
        session,
        user.username,
        "alert_rule.create",
        row.id,
        {"name": row.name},
        before=None,
        after=_serialize_rule(row),
    )
    return {"id": row.id, "name": row.name}


@router.post("/rules/backtest")
def backtest_alert_rule(
    body: dict,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.operator)),
) -> dict:
    """Simulate a threshold alert rule over the last 7 days in VictoriaMetrics (Step 7 / C4)."""
    from datetime import datetime, timedelta, timezone
    from sentinel.alerts.engine import _compare
    from sentinel.stores.metrics import MetricsClient, StoreUnavailable

    query = str(body.get("query", "")).strip()
    op = str(body.get("op", ">"))
    threshold = float(body.get("threshold", 0.0))
    if not query:
        raise HTTPException(status_code=400, detail="query is required")

    metrics: MetricsClient = request.app.state.metrics
    now = datetime.now(timezone.utc)
    try:
        series = metrics.range(query, now - timedelta(days=7), now, 300)
    except StoreUnavailable:
        return {"fire_count": 0, "estimated_pages_per_day": 0.0, "sample_timestamps": [], "degraded": True}

    hits: list[str] = []
    for ser in series:
        for at, val in ser.points:
            if _compare(val, op, threshold):
                hits.append(at.isoformat().replace("+00:00", "Z"))
    return {
        "fire_count": len(hits),
        "estimated_pages_per_day": round(len(hits) / 7.0, 2),
        "sample_timestamps": hits[:25],
        "degraded": False,
    }
