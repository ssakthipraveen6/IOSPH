"""Anomalies API: list, explain ("What changed?"), verdict tuning (Step 4 / A8–A10)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from sentinel.audit import record as audit_record
from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.changes_store import HostChangeRow
from sentinel.correlate.rootcause import rank as rank_causes
from sentinel.db import get_session
from sentinel.envscope import request_scope
from sentinel.inventory.depmap import build_dependency_map
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import ChangeRow
from sentinel.jobs.db_jobs import DbQueryStatRow
from sentinel.predict.store import AnomalyRow, LogPatternRow
from sentinel.settings_store import SettingRow
from sentinel.timeutil import iso_utc as _iso

router = APIRouter(prefix="/api/anomalies", tags=["anomalies"])

_TUNING_SECTION = "anomaly_tuning"
_EXPLAIN_TTL = timedelta(minutes=10)


def _serialize(row: AnomalyRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "app": row.app,
        "signal": row.signal,
        "family": row.family,
        "entity_kind": row.entity_kind,
        "entity": row.entity,
        "detector": row.detector,
        "started": _iso(row.started),
        "last_seen": _iso(row.last_seen),
        "ended": _iso(row.ended),
        "peak_score": row.peak_score,
        "confidence": row.confidence,
        "message": row.message,
        "verdict": row.verdict,
        "verdict_by": row.verdict_by,
        "verdict_at": _iso(row.verdict_at),
    }


def _load_tuning(session: Session) -> dict[str, float]:
    row = session.get(SettingRow, _TUNING_SECTION)
    if row is None or not isinstance(row.data, dict):
        return {}
    return {str(k): float(v) for k, v in row.data.items()}


def _save_tuning(session: Session, data: dict[str, float], by: str, now: datetime) -> None:
    row = session.get(SettingRow, _TUNING_SECTION)
    if row is None:
        session.add(SettingRow(section=_TUNING_SECTION, data=dict(data)))
    else:
        row.data = dict(data)


@router.get("")
@cached_view(10.0)
def list_anomalies(
    request: Request,
    app: str | None = None,
    family: str | None = None,
    entity: str | None = None,
    status: Literal["open", "all"] = "open",
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    scope = request_scope(request)
    q = select(AnomalyRow).order_by(desc(AnomalyRow.started))
    if status == "open":
        q = q.where(AnomalyRow.ended.is_(None))
    if app:
        q = q.where(AnomalyRow.app == app)
    if family:
        q = q.where(AnomalyRow.family == family)
    if entity:
        q = q.where(AnomalyRow.entity == entity)
    if from_ts:
        q = q.where(AnomalyRow.started >= from_ts)
    if to_ts:
        q = q.where(AnomalyRow.started <= to_ts)

    rows = [r for r in session.scalars(q.limit(500)).all() if scope.has_home_app(r.app)]
    return {"anomalies": [_serialize(r) for r in rows]}


@router.get("/tuning")
def get_tuning(
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return {"overrides": _load_tuning(session)}


@router.post("/tuning/reset")
def reset_tuning(
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    before = {"overrides": _load_tuning(session)}
    _save_tuning(session, {}, user.username, now)
    audit_record(
        session,
        actor=user.username,
        action="anomaly.tuning.reset",
        target="anomaly_tuning",
        detail={},
        before=before,
        after={"overrides": {}},
    )
    session.commit()
    return {"overrides": {}}


@router.get("/{anomaly_id}/explain")
def explain_anomaly(
    anomaly_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(AnomalyRow, anomaly_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Anomaly not found")
    now = datetime.now(timezone.utc)
    cached = row.explain or {}
    cached_at_raw = cached.get("cached_at")
    if cached_at_raw:
        try:
            cached_at = datetime.fromisoformat(str(cached_at_raw).replace("Z", "+00:00"))
            if (now - cached_at) < _EXPLAIN_TTL:
                return {"anomaly": _serialize(row), **cached}
        except ValueError:
            pass

    store: InventoryStore = request.app.state.inventory_store
    dep_map = build_dependency_map(store.current)
    win_start = row.started - timedelta(hours=1)
    win_end = (row.ended or now) + timedelta(minutes=15)

    patterns = [
        {"template": p.template, "count_10m": p.count_10m, "baseline_10m": p.baseline_10m, "flag": p.flag}
        for p in session.scalars(
            select(LogPatternRow)
            .where(LogPatternRow.app == row.app, LogPatternRow.flag.in_(("new", "new_exception", "surging")))
            .order_by(desc(LogPatternRow.count_10m))
            .limit(5)
        ).all()
    ]
    db_queries = [
        {"queryid": dq.queryid, "query_text": dq.query_text, "mean_ms": dq.mean_ms, "calls": dq.calls}
        for dq in session.scalars(
            select(DbQueryStatRow)
            .where(DbQueryStatRow.app == row.app, DbQueryStatRow.bucket >= win_start)
            .order_by(desc(DbQueryStatRow.mean_ms))
            .limit(5)
        ).all()
    ]
    snow_changes = session.scalars(
        select(ChangeRow).where(ChangeRow.planned_start >= now - timedelta(hours=24)).limit(10)
    ).all()
    host_changes = session.scalars(
        select(HostChangeRow)
        .where(HostChangeRow.app == row.app, HostChangeRow.at >= now - timedelta(hours=24))
        .order_by(desc(HostChangeRow.at))
        .limit(10)
    ).all()
    changes_out = [
        {"kind": "servicenow", "id": c.number, "summary": c.short_description, "at": _iso(c.planned_start)}
        for c in snow_changes
    ] + [
        {"kind": "host", "id": hc.id, "summary": f"{hc.host}: {hc.path} ({hc.change})", "at": _iso(hc.at)}
        for hc in host_changes
    ]

    nearby_anoms = session.scalars(
        select(AnomalyRow).where(AnomalyRow.started >= win_start, AnomalyRow.started <= win_end)
    ).all()
    causes = [
        {
            "node": c.node,
            "score": c.score,
            "first_anomaly_at": _iso(c.first_anomaly_at),
            "signals": c.signals,
            "change": c.change,
            "evidence": c.evidence,
        }
        for c in rank_causes(f"app:{row.app}", dep_map, nearby_anoms, [*snow_changes, *host_changes])[:5]
    ]

    ai_summary: str | None = None
    ai_client = getattr(request.app.state, "ai", None)
    if ai_client is not None:
        try:
            prompt = (
                f"Summarize anomaly on app={row.app}, signal={row.signal}, entity={row.entity}: {row.message}. "
                f"Top templates={len(patterns)}, causes={[c['evidence'] for c in causes[:2]]}."
            )
            ai_summary = str(ai_client.ask(prompt))
        except Exception:
            ai_summary = None

    explain_payload: dict[str, Any] = {
        "cached_at": _iso(now),
        "samples": cached.get("samples", []),
        "log_patterns": patterns,
        "slow_queries": db_queries,
        "changes": changes_out,
        "root_causes": causes,
        "ai_summary": ai_summary,
        "ai_configured": ai_client is not None,
    }
    row.explain = explain_payload
    session.commit()
    return {"anomaly": _serialize(row), **explain_payload}


class VerdictBody(BaseModel):
    verdict: Literal["not_anomaly", "real"]


@router.post("/{anomaly_id}/verdict")
def set_verdict(
    anomaly_id: str,
    body: VerdictBody,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(AnomalyRow, anomaly_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Anomaly not found")
    now = datetime.now(timezone.utc)
    before = {
        "verdict": row.verdict,
        "verdict_by": row.verdict_by,
        "verdict_at": _iso(row.verdict_at),
    }
    row.verdict = body.verdict
    row.verdict_by = user.username
    row.verdict_at = now
    session.flush()

    raised_to: float | None = None
    if body.verdict == "not_anomaly":
        recent_false = session.scalars(
            select(AnomalyRow).where(
                AnomalyRow.app == row.app,
                AnomalyRow.signal == row.signal,
                AnomalyRow.verdict == "not_anomaly",
                AnomalyRow.verdict_at >= now - timedelta(days=7),
            )
        ).all()
        if len(recent_false) >= 3:
            tuning = _load_tuning(session)
            tkey = f"{row.app}/{row.signal}"
            cur_bump = tuning.get(tkey, 0.0)
            new_bump = min(2.0, round(cur_bump + 0.5, 2))
            tuning[tkey] = new_bump
            _save_tuning(session, tuning, user.username, now)
            raised_to = new_bump

    audit_record(
        session,
        actor=user.username,
        action="anomaly.verdict",
        target=anomaly_id,
        detail={"verdict": body.verdict, "app": row.app, "signal": row.signal, "z_bump": raised_to},
        before=before,
        after={
            "verdict": row.verdict,
            "verdict_by": row.verdict_by,
            "verdict_at": _iso(row.verdict_at),
            "z_bump": raised_to,
        },
    )
    session.commit()
    return {"anomaly": _serialize(row), "z_bump": raised_to}
