"""``GET /api/leadership``: one page for the DevOps leadership on our tools.

Only the DevOps tools in the inventory and the infra they depend on. Every number comes
from data SENTINEL already keeps; where a source is missing the block says so (state
"no_data" + reason) instead of showing a made-up value.

Blocks: availability against each app's SLO, P1/P2 on our tools (ServiceNow), response
times, where problems started (our tools / shared infra / a change), change failure rate,
DR and restore tests (inventory/dr-tests.yaml), CVEs past patch SLA, certificates and
licences expiring, top risks, and the shared-infra totals (see api/shared_infra.py).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from statistics import mean
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertRow
from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.correlate.engine import ProblemRow
from sentinel.correlate.missed import ci_owners
from sentinel.db import get_session
from sentinel.demo.guard import hide_demo
from sentinel.drtests import dr_status, load_dr_tests
from sentinel.envscope import request_scope
from sentinel.itsm.models import changes_between, priority_label
from sentinel.security.scan import CveFindingRow
from sentinel.sharedinfra import aware, problem_apps, problem_end, problem_root

router = APIRouter(prefix="/api/leadership", tags=["leadership"])
logger = logging.getLogger(__name__)

EXPIRY_DAYS = 30
CHANGE_LINK_HOURS = 24


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat().replace("+00:00", "Z") if dt else None


def _avg_minutes(deltas: list[timedelta]) -> float | None:
    return round(mean(d.total_seconds() / 60.0 for d in deltas), 1) if deltas else None


def _owner_of(inv: Any, apps: list[str], item: str) -> str:
    if item.startswith("shared/") and item[7:] in inv.shared:
        return inv.shared[item[7:]].owner_group
    comp = inv.components.get(item)
    if comp is not None:
        return comp.owner_group
    for a in apps:
        f = inv.apps.get(a)
        if f is not None:
            return f.owner_group
    return ""


def leadership_report(request: Request, session: Session, days: int, user: Any = None) -> dict[str, Any]:
    from sentinel.api.licences import licence_data
    from sentinel.api.risks import get_risks
    from sentinel.api.shared_infra import servicenow_client, shared_infra_report
    from sentinel.api.slos import list_slos

    now = datetime.now(timezone.utc)
    start = now - timedelta(days=days)
    prev_start = start - timedelta(days=days)
    inv = request.app.state.inventory_store.current
    scope = request_scope(request)
    settings = request.app.state.settings
    sources: dict[str, str] = {}
    apps = sorted(a for a, f in inv.apps.items() if scope.has_app(a) and getattr(f, "enabled", True))
    app_set = set(apps)
    tool_cis = {ci: app for ci, (app, _c) in ci_owners(inv).items() if app in app_set}

    # Availability against each app's SLO (same rule as the SLOs view).
    slo_rows = [s for s in list_slos.__wrapped__(request, user)["slos"] if s["app"] in app_set]
    with_data = [s for s in slo_rows if s.get("sli") is not None]
    availability = {
        "state": "ok" if with_data else "no_data",
        "reason": None if with_data else "No availability samples yet (sentinel_component_status)",
        "met": sum(1 for s in with_data if s["state"] == "ok"),
        "total": len(with_data),
        "below": [s["app"] for s in with_data if s["state"] != "ok"],
        "apps": [
            {"app": s["app"], "objective": s["objective"], "sli": s.get("sli"), "budget_left_pct": s.get("budget_left_pct"),
             "state": s["state"]}
            for s in slo_rows
        ],
    }

    # SENTINEL problems on our apps: where they started, and how long they lasted.
    problems = hide_demo(session.scalars(select(ProblemRow).where(ProblemRow.started_at >= start)).all(), lambda p: p.id)
    problems = [p for p in problems if problem_apps(p) & app_set]
    alert_ids = {a for p in problems for a in (p.alerts or [])}
    alerts_by_id = {a.id: a for a in session.scalars(select(AlertRow).where(AlertRow.id.in_(alert_ids))).all()} if alert_ids else {}
    causes: dict[str, dict[str, int]] = {k: {"problems": 0, "minutes": 0} for k in ("ours", "shared", "change")}
    durations: list[timedelta] = []
    for p in problems:
        root = problem_root(p) or str(p.root)
        kind = "shared" if root.startswith("shared/") else "change" if p.likely_change else "ours"
        end = problem_end(p, alerts_by_id)
        started = aware(p.started_at)
        minutes = int(((end or now) - started).total_seconds() // 60) if started else 0
        causes[kind]["problems"] += 1
        causes[kind]["minutes"] += max(0, minutes)
        if end is not None and started is not None:
            durations.append(end - started)

    # MTTA: critical alerts on our apps acknowledged by on-call.
    acked = session.scalars(
        select(AlertRow).where(AlertRow.started_at >= start, AlertRow.acknowledged_at.is_not(None))
    ).all()
    mtta = _avg_minutes([
        aware(a.acknowledged_at) - aware(a.started_at) for a in acked
        if a.severity == "critical" and a.component_id.split("/", 1)[0] in app_set
        and aware(a.acknowledged_at) >= aware(a.started_at)
    ])

    # P1 / P2 on our tools from ServiceNow (this period and the one before).
    p_counts = {"p1": None, "p2": None, "prev_p1": None, "prev_p2": None}
    snow_mttr: float | None = None
    with servicenow_client(request) as snow:
        if snow is None:
            sources["servicenow"] = "not_configured"
        elif not tool_cis:
            sources["servicenow"] = "no_cis"
        else:
            try:
                incs = hide_demo(snow.incidents(sorted(tool_cis), prev_start, now), lambda i: i.number)
                sources["servicenow"] = "ok"
                cur = [i for i in incs if i.opened_at and aware(i.opened_at) >= start]
                old = [i for i in incs if i.opened_at and aware(i.opened_at) < start]
                p_counts = {
                    "p1": sum(1 for i in cur if priority_label(i.priority) == "P1"),
                    "p2": sum(1 for i in cur if priority_label(i.priority) == "P2"),
                    "prev_p1": sum(1 for i in old if priority_label(i.priority) == "P1"),
                    "prev_p2": sum(1 for i in old if priority_label(i.priority) == "P2"),
                }
                snow_mttr = _avg_minutes([
                    aware(i.resolved_at) - aware(i.opened_at) for i in cur
                    if priority_label(i.priority) in ("P1", "P2") and i.resolved_at and aware(i.resolved_at) >= aware(i.opened_at)
                ])
            except Exception as exc:  # noqa: BLE001 - ServiceNow down must not hide the rest
                logger.warning("leadership: ServiceNow incidents not read: %s", exc)
                sources["servicenow"] = "unavailable"
    response = {
        "mtta_minutes": mtta,
        "mttr_minutes": snow_mttr if snow_mttr is not None else _avg_minutes(durations),
        "mttr_source": "servicenow" if snow_mttr is not None else ("sentinel" if durations else None),
        "mttd_minutes": None,
        "mttd_reason": "Needs the time each ServiceNow incident was first noticed; not recorded yet",
    }

    # Change failure rate: changes on our CIs followed by a problem on the same app within 24 h.
    changes = hide_demo(session.scalars(changes_between(start, now)).all(), lambda c: c.number)
    changes = [c for c in changes if c.ci in tool_cis and not c.number.upper().startswith("RITM")]
    caused = 0
    for c in changes:
        at = aware(c.actual_start or c.planned_start)
        if at is None or at < start:
            continue
        app = tool_cis[c.ci]
        if any(
            p.likely_change == c.number
            or (app in problem_apps(p) and timedelta(0) <= aware(p.started_at) - at <= timedelta(hours=CHANGE_LINK_HOURS))
            for p in problems
        ):
            caused += 1
    counted = [c for c in changes if aware(c.actual_start or c.planned_start) and aware(c.actual_start or c.planned_start) >= start]
    change_block = {
        "total": len(counted),
        "caused_problem": caused,
        "failure_pct": round(100.0 * caused / len(counted), 1) if counted else None,
        "state": "ok" if counted else "no_data",
        "reason": None if counted else "No ServiceNow changes on our CIs in this period",
    }

    # DR and restore tests.
    store = request.app.state.inventory_store
    dr_file, dr_path, dr_error = load_dr_tests([store.directory, *getattr(store, "extra_dirs", [])])
    dr_rows = dr_status(dr_file, apps)
    dr = {
        "state": "ok" if dr_file else "no_data",
        "reason": dr_error or (None if dr_file else "No inventory/dr-tests.yaml yet"),
        "file": dr_path,
        "ok": sum(1 for r in dr_rows if r["ok"]),
        "total": len(dr_rows),
        "apps": dr_rows,
    }

    # CVEs on our tool hosts past their patch SLA.
    crit_days, high_days = settings.cve_sla_critical_days, settings.cve_sla_high_days
    open_cves = [
        f for f in session.scalars(select(CveFindingRow).where(CveFindingRow.closed_at.is_(None))).all()
        if scope.has_host(f.host) and f.app in app_set
    ]
    security = {
        "sla_days": {"critical": crit_days, "high": high_days},
        "critical_open": sum(1 for f in open_cves if f.severity == "CRITICAL"),
        "high_open": sum(1 for f in open_cves if f.severity == "HIGH"),
        "critical_past_sla": sum(1 for f in open_cves if f.severity == "CRITICAL" and (now - aware(f.first_seen)).days > crit_days),
        "high_past_sla": sum(1 for f in open_cves if f.severity == "HIGH" and (now - aware(f.first_seen)).days > high_days),
        "state": "ok" if open_cves else "no_data",
        "reason": None if open_cves else "No open CVE findings (CVE scan off or all fixed)",
    }

    # Certificates and licences expiring soon.
    expiring: list[dict[str, Any]] = []
    try:
        lic = licence_data(request, session)
        for item in lic["licences"]:
            if item.get("days_left") is not None and item["days_left"] <= EXPIRY_DAYS and item.get("app") in app_set:
                expiring.append({"kind": "licence", "name": item.get("product") or "", "app": item.get("app"), "days_left": item["days_left"]})
        for c in lic["certificates"]:
            if c.get("days_left") is not None and c["days_left"] <= EXPIRY_DAYS and (not c.get("apps") or any(a in app_set for a in c["apps"])):
                expiring.append({"kind": "certificate", "name": c.get("subject") or (c.get("locations") or [""])[0],
                                 "app": c.get("app") or "", "days_left": int(c["days_left"])})
        for cr in lic.get("credentials") or []:
            if cr.get("kind") == "certificate":
                continue  # already listed as a certificate
            if cr.get("days_left") is not None and cr["days_left"] <= EXPIRY_DAYS and (
                    cr.get("app") in app_set or any(a in app_set for a in cr.get("used_by") or [])):
                expiring.append({"kind": cr.get("kind") or "credential", "name": cr.get("credential") or "",
                                 "app": cr.get("app") or "", "days_left": int(cr["days_left"])})
        sources["licences"] = "ok"
    except Exception as exc:  # noqa: BLE001
        logger.warning("leadership: licences not read: %s", exc)
        sources["licences"] = "unavailable"
    expiring.sort(key=lambda e: e["days_left"])

    # Top risks (same list as Correlation > At risk), with the owner team.
    risks: list[dict[str, Any]] = []
    try:
        rk = get_risks.__wrapped__(request, user, session)
        for r in rk["items"][:8]:
            risks.append({**r, "owner": _owner_of(inv, r.get("apps") or [], str(r.get("item") or ""))})
        sources["risks"] = "ok" if not rk.get("unavailable") else "partial"
    except Exception as exc:  # noqa: BLE001
        logger.warning("leadership: risks not read: %s", exc)
        sources["risks"] = "unavailable"

    shared = shared_infra_report(request, session, days, now=now, user=user)
    total_minutes = sum(v["minutes"] for v in causes.values())

    # Alert precision & duplicate alert ratio (R14 / E5.2)
    window_alerts = hide_demo(
        session.scalars(select(AlertRow).where(AlertRow.started_at >= start)).all(),
        lambda a: a.id,
    )
    total_alerts = len(window_alerts)
    noise_alerts = sum(1 for a in window_alerts if getattr(a, "noise", False))
    folded_total = sum(max(0, int(getattr(p, "folded_alerts", 1) or 1) - 1) for p in problems)
    alert_quality = {
        "total_alerts": total_alerts,
        "noise_alerts": noise_alerts,
        "precision_pct": round(100.0 * (total_alerts - noise_alerts) / total_alerts, 1) if total_alerts else None,
        "duplicate_pct": round(100.0 * folded_total / total_alerts, 1) if total_alerts else None,
    }

    return {
        "days": days,
        "generated_at": _iso(now),
        "apps": apps,
        "sources": {**sources, **{f"shared_{k}": v for k, v in shared["sources"].items()}},
        "availability": availability,
        "incidents": {**p_counts, "state": "ok" if p_counts["p1"] is not None else "no_data",
                      "reason": None if p_counts["p1"] is not None else "ServiceNow incidents not available"},
        "response": response,
        "causes": {**causes, "shared_pct": round(100.0 * causes["shared"]["minutes"] / total_minutes, 1) if total_minutes else None},
        "changes": change_block,
        "dr": dr,
        "security": security,
        "expiring": expiring[:20],
        "expiring_count": len(expiring),
        "risks": risks,
        "shared_infra": shared["totals"],
        "alert_quality": alert_quality,
    }


@router.get("")
@cached_view(300.0)
def get_leadership(
    request: Request,
    days: int = Query(default=30, ge=7, le=90),
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    return leadership_report(request, session, days, user)
