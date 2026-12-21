"""Product Scorecard API (GET /api/scorecard)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.changes_store import HostChangeRow
from sentinel.correlate.engine import ProblemRow
from sentinel.db import get_session
from sentinel.envscope import request_scope, sample_in_scope, scoped_range, series_filter
from sentinel.health.rollup import app_status
from sentinel.itsm.models import changes_between
from sentinel.journeys.schedule import last_runs
from sentinel.security.scan import CveFindingRow
from sentinel.stores.metrics import StoreUnavailable, call_instant_by_name

router = APIRouter(prefix="/api/scorecard", tags=["scorecard"])


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(0.95 * (len(s) - 1))))
    return round(s[idx], 1)


@router.get("")
@cached_view(30.0)
def get_scorecard(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Per-product scorecard: healthy components %, p95 latency + same-source delta, change points, CVEs, dominant layer."""
    from sentinel.api.topology import request_states

    inv = request.app.state.inventory_store.current
    metrics = request.app.state.metrics
    scope = request_scope(request)
    now = datetime.now(timezone.utc)
    states = request_states(request, now)

    lat_by_app: dict[str, list[float]] = {}
    prev_lat_by_app: dict[str, list[float]] = {}
    unavailable = False
    try:
        inst = call_instant_by_name(metrics, ["url_response_ms"], extra_filters=series_filter(scope))
        for s in inst.get("url_response_ms", []):
            if not sample_in_scope(s.labels, scope):
                continue
            app_id = s.labels.get("sentinel_app")
            if app_id:
                lat_by_app.setdefault(app_id, []).append(float(s.value))
        # Earlier window samples from the same metric source for previous-period comparison
        for s in scoped_range(metrics, "url_response_ms", now - timedelta(hours=2), now - timedelta(hours=1), 300, scope):
            if not sample_in_scope(s.labels, scope):
                continue
            app_id = s.labels.get("sentinel_app")
            if app_id and s.points:
                prev_lat_by_app.setdefault(app_id, []).extend(float(p[1]) for p in s.points if p[1] is not None)
    except StoreUnavailable:
        unavailable = True

    open_cves_by_app: dict[str, int] = {}
    for finding in session.scalars(select(CveFindingRow).where(CveFindingRow.closed_at.is_(None))).all():
        if scope.has_host(finding.host):
            open_cves_by_app[finding.app] = open_cves_by_app.get(finding.app, 0) + 1

    host_changes_by_app: dict[str, int] = {}
    since = now - timedelta(days=7)
    for hc in session.scalars(select(HostChangeRow).where(HostChangeRow.at >= since)).all():
        if hc.app and scope.has_host(hc.host):
            host_changes_by_app[hc.app] = host_changes_by_app.get(hc.app, 0) + 1

    itil_changes = list(session.scalars(changes_between(since, now + timedelta(days=1))).all())

    layer_by_app: dict[str, str] = {}
    for prob in session.scalars(select(ProblemRow).where(ProblemRow.status == "open")).all():
        for raw_app in (prob.affected_apps or []):
            app_id = raw_app.removeprefix("app:")
            layer_by_app.setdefault(app_id, prob.layer or "infra")

    products: list[dict[str, Any]] = []
    for app_id, app_file in sorted(inv.apps.items()):
        if not app_file.enabled or not scope.has_home_app(app_id):
            continue

        rollup = app_status(app_id, states, inv)
        total_comps = len(app_file.components)
        healthy_comps = sum(
            1
            for c in app_file.components
            if (st := states.get(f"{app_id}/{c.id}")) is not None and st.status == "healthy"
        )
        availability_pct = round((healthy_comps / total_comps) * 100.0, 1) if total_comps > 0 else 100.0

        journey_durs = [
            float(rec["duration_ms"])
            for rec in last_runs(session, app_id)
            if rec.get("duration_ms") is not None
        ]
        # Keep p95_journey_ms and p95_prev_ms from the same source so deltas are apples-to-apples.
        if journey_durs:
            p95_ms = _p95(journey_durs)
            prev_ms = None
        else:
            p95_ms = _p95(lat_by_app.get(app_id, []))
            prev_ms = _p95(prev_lat_by_app.get(app_id, [])) if p95_ms is not None else None

        app_hosts = {h for c in app_file.components for h in c.hosts}
        change_pts = host_changes_by_app.get(app_id, 0) + sum(
            1 for ch in itil_changes if ch.ci in app_hosts or ch.ci == app_id
        )

        products.append({
            "app": app_id,
            "name": app_file.name,
            "status": rollup.status,
            "availability_pct": availability_pct,
            "p95_journey_ms": p95_ms,
            "p95_prev_ms": prev_ms,
            "change_points": change_pts,
            "open_cves": open_cves_by_app.get(app_id, 0),
            "dominant_cause_layer": layer_by_app.get(app_id, "none"),
        })

    return {"unavailable": unavailable, "products": products}
