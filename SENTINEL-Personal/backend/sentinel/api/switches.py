"""API endpoints for inspecting and toggling SENTINEL switches."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.jobs.registry import default_jobs
from sentinel.switches import SwitchState, save_switch, switches_for, switches_for_request

router = APIRouter(tags=["switches"])

ALL_VIEW_IDS: tuple[str, ...] = (
    "home",
    "estate",
    "problems",
    "correlation",
    "alerts",
    "actions",
    "infrastructure",
    "apps",
    "hosts",
    "databases",
    "kubernetes",
    "network-edge",
    "storage",
    "health-checks",
    "logs",
    "anomalies",
    "tracing",
    "metrics",
    "changes",
    "capacity",
    "licences",
    "versions",
    "security",
    "management",
    "leadership",
    "reports",
    "alert-rules",
    "inventory",
    "collectors",
    "readiness",
    "platform-health",
    "access-audit",
    "settings",
    "status",
    "avi-nas",
    "maintenance",
    "ask",
)

_LEGACY_VIEW_IDS: tuple[str, ...] = (
    "impact",
    "dependencies",
    "incidents",
    "issues",
    "approvals",
    "fix-actions",
    "infra-health",
    "catalog",
    "services",
    "traces",
    "dashboards",
    "scorecard",
    "slos",
    "excel-dashboards",
    "features",
)

ALL_COLLECTORS: tuple[str, ...] = (
    "avi", "avi_members", "nas", "postgres", "otel", "k8s", "connections", "k8s_volumes", "traces",
    "jira", "github", "journeys", "dynatrace",
    "anomaly_slowness", "anomaly_resource", "anomaly_logs", "anomaly_errors", "db_queries",
)
ALL_CORRELATION_RULES: tuple[str, ...] = ("default", "recent_change", "vip_vs_local", "shared_nas", "k8s_workload", "k8s_volume_mount", "ldap_shared", "sso_shared", "shared_suspect")


class SwitchUpdate(BaseModel):
    on: bool
    reason: str | None = None
    until: datetime | None = None


def _serialize_state(st: SwitchState, key: str, label: str, yaml_file: str | None = None, region: str | None = None) -> dict[str, Any]:
    locked = st.source == "yaml" and not st.on
    return {
        "key": key,
        "label": label,
        "on": st.on,
        "source": st.source,
        "by": st.by,
        "at": st.at.isoformat() if st.at else None,
        "reason": st.reason,
        "until": st.until.isoformat() if st.until else None,
        "locked_by_yaml": locked,
        "yaml_file": yaml_file if locked else None,
        "region": region,
    }


@router.get("/api/switches")
def get_switches_tree(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict[str, Any]:
    sw = switches_for_request(request)
    inv = request.app.state.inventory_store.current

    views = [_serialize_state(sw.state("view", vid), vid, vid) for vid in ALL_VIEW_IDS]
    collectors = [_serialize_state(sw.state("collector", cid), cid, cid) for cid in ALL_COLLECTORS]
    jobs = [_serialize_state(sw.state("job", j.name), j.name, j.name) for j in default_jobs()]
    correlation_rules = [
        _serialize_state(sw.state("correlation_rule", rid), rid, rid)
        for rid in ALL_CORRELATION_RULES
    ]

    apps_tree: dict[str, Any] = {}
    for app_id, app in sorted(inv.apps.items()):
        yaml_file = f"apps/{app_id}.yaml"
        app_st = sw.state("app", app_id)
        apps_tree[app_id] = {
            **_serialize_state(app_st, app_id, app.name, yaml_file=yaml_file, region=app.region),
            "regions": list(app.regions),
            "components": [
                _serialize_state(
                    sw.state("component", f"{app_id}/{c.id}"),
                    f"{app_id}/{c.id}",
                    c.name,
                    yaml_file=yaml_file,
                    region=c.region,
                )
                for c in app.components
                if c.kind != "custom_check"
            ],
            "node_groups": [
                _serialize_state(
                    sw.state("group", f"{app_id}/{g.id}"),
                    f"{app_id}/{g.id}",
                    g.name,
                    yaml_file=yaml_file,
                    region=g.region,
                )
                for g in app.node_groups
            ],
            "checks": [
                _serialize_state(
                    sw.state("check", f"{app_id}/{c.id}"),
                    f"{app_id}/{c.id}",
                    c.name,
                    yaml_file=yaml_file,
                    region=c.region,
                )
                for c in app.components
                if c.kind == "custom_check"
            ],
            "log_rules": [
                _serialize_state(
                    sw.state("log_rule", f"{app_id}/{lr.source}"),
                    f"{app_id}/{lr.source}",
                    lr.source,
                    yaml_file=yaml_file,
                )
                for lr in app.log_rules
            ],
            "signals": [
                _serialize_state(
                    sw.state("signal", f"{app_id}/{sid}"),
                    f"{app_id}/{sid}",
                    sig.title or sid,
                    yaml_file=yaml_file,
                )
                for sid, sig in app.signals.items()
            ],
            "log_patterns": [
                _serialize_state(
                    sw.state("log_pattern", f"{app_id}/{lpid}"),
                    f"{app_id}/{lpid}",
                    lpid,
                    yaml_file=yaml_file,
                )
                for lpid in app.log_patterns
            ],
        }

    return {
        "views": views,
        "collectors": collectors,
        "jobs": jobs,
        "correlation_rules": correlation_rules,
        "apps": apps_tree,
    }


def _known_keys(request: Request, kind: str) -> set[str] | None:
    """Every key that exists for ``kind`` (in both environments), or None for an unknown kind."""
    if kind == "view":
        return set(ALL_VIEW_IDS) | set(_LEGACY_VIEW_IDS)
    if kind == "collector":
        return set(ALL_COLLECTORS)
    if kind == "job":
        return {j.name for j in default_jobs()}
    if kind == "correlation_rule":
        return set(ALL_CORRELATION_RULES)
    store = request.app.state.inventory_store
    inv = getattr(store, "everything", store.current)
    if kind == "app":
        return set(inv.apps)
    keys: set[str] = set()
    for app_id, app in inv.apps.items():
        if kind in ("component", "check"):
            keys.update(f"{app_id}/{c.id}" for c in app.components)
        elif kind == "group":
            keys.update(f"{app_id}/{g.id}" for g in app.node_groups)
        elif kind == "signal":
            keys.update(f"{app_id}/{sid}" for sid in app.signals)
        elif kind == "log_pattern":
            keys.update(f"{app_id}/{pid}" for pid in app.log_patterns)
        elif kind == "log_rule":
            keys.update(f"{app_id}/{lr.source}" for lr in app.log_rules)
        else:
            return None
    return keys


def _check_known(request: Request, kind: str, key: str) -> None:
    known = _known_keys(request, kind)
    if known is None:
        raise HTTPException(status_code=400, detail=f"unknown switch kind '{kind}'")
    if key not in known:
        raise HTTPException(status_code=404, detail=f"no {kind} called '{key}'")


@router.put("/api/switches/{kind}/{key:path}")
def set_switch(
    kind: str,
    key: str,
    payload: SwitchUpdate,
    request: Request,
    user: SessionUser = Depends(require_role(Role.admin)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if not payload.on and (not payload.reason or not payload.reason.strip()):
        raise HTTPException(status_code=400, detail="reason is required when switching off")
    _check_known(request, kind, key)

    legacy_key: str | None = None
    if kind == "view":
        from sentinel.switches import _LEGACY_TO_NEW_VIEW
        if key in _LEGACY_TO_NEW_VIEW:
            legacy_key = key
            key = _LEGACY_TO_NEW_VIEW[key]

    # Check the YAML lock against the whole inventory, so the PROD/STG toggle cannot hide it.
    store = request.app.state.inventory_store
    whole = getattr(store, "everything", store.current)
    current = switches_for(session, whole, datetime.now(timezone.utc)).state(kind, key)
    if payload.on and current.source == "yaml" and not current.on:
        raise HTTPException(
            status_code=409,
            detail=f"{kind}:{key} is locked off in YAML and cannot be enabled from the UI",
        )

    until = payload.until
    if until is not None and until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)

    save_switch(
        session=session,
        kind=kind,
        key=key,
        on=payload.on,
        by=user.username,
        reason=payload.reason,
        until=until,
    )
    # Invalidate request cache so response reflects updated state
    if hasattr(request.state, "switches"):
        delattr(request.state, "switches")
    updated = switches_for_request(request).state(kind, key)
    return _serialize_state(updated, key, key)


def get_ui_config(request: Request) -> dict[str, Any]:
    """Build UI phase & switched-off view metadata for /api/bootstrap."""
    sw = switches_for_request(request)
    views_off: list[str] = []
    views_off_detail: dict[str, dict[str, Any]] = {}
    for vid in ALL_VIEW_IDS:
        st = sw.state("view", vid)
        if not st.on:
            views_off.append(vid)
            views_off_detail[vid] = {
                "by": st.by,
                "at": st.at.isoformat() if st.at else None,
                "reason": st.reason,
                "until": st.until.isoformat() if st.until else None,
            }
    return {
        "ui_max_phase": request.app.state.settings.ui_max_phase,
        "views_off": views_off,
        "views_off_detail": views_off_detail,
    }
