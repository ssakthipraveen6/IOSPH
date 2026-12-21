"""Status of shared infrastructure items (Avi controllers, LDAP/SSO, NAS filers, PostgreSQL, Kubernetes).

Shared items have no ``sentinel_component_status`` of their own, so the maps showed them as
"No data" everywhere. This module works out a status per item, in this order:

1. ``alert``   - an open alert on ``shared/<id>`` (critical or warning) wins.
2. ``check``   - a direct check: a ``sentinel_component_status`` for ``shared/<id>``, or the
                 LDAP/SSO checks (``sentinel_ldap_up`` / ``sentinel_sso_up`` with ``shared_id``).
3. ``not_ready`` - the check could not run (``sentinel_shared_check_not_ready``): no data, with why.
4. ``derived`` - from the components that depend on the item (``depends_on: [shared/<id>]``):
                 none with data -> no data; at least 2 and half or more critical -> critical;
                 any critical or warning -> warning; else healthy.

Each result has ``status``, ``source`` and ``reason`` so the UI can say where it came from.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

_REAL = ("healthy", "warning", "critical")
UP_METRICS = ("sentinel_ldap_up", "sentinel_sso_up")
NOT_READY_METRIC = "sentinel_shared_check_not_ready"


@dataclass(frozen=True)
class SharedState:
    status: str
    source: str
    reason: str


def _status_of(st: Any) -> str:
    return str(getattr(st, "status", "no_data")) if st is not None else "no_data"


def dependents(inv: Any, shared_id: str) -> list[str]:
    """Component ids (``app/comp``) of enabled apps whose ``depends_on`` names ``shared/<id>``."""
    target = f"shared/{shared_id}"
    out: list[str] = []
    for app_id, app in sorted(inv.apps.items()):
        if not getattr(app, "enabled", True):
            continue
        for c in app.components:
            if getattr(c, "enabled", True) and target in (c.depends_on or []):
                out.append(f"{app_id}/{c.id}")
    return out


def shared_states(
    inv: Any,
    comp_states: dict[str, Any],
    *,
    up: dict[str, float] | None = None,
    not_ready: dict[str, str] | None = None,
    alerts: Iterable[tuple[str, str]] = (),
) -> dict[str, SharedState]:
    """``{"shared/<id>": SharedState}`` for every shared item in ``inv``.

    ``up``: lowest LDAP/SSO check value per shared id (1 = up, 0 = down).
    ``not_ready``: reason per shared id when its check could not run.
    ``alerts``: ``(component_id, severity)`` of open alerts.
    """
    up = up or {}
    not_ready = not_ready or {}
    alert_sev: dict[str, str] = {}
    for comp_id, sev in alerts:
        if not str(comp_id).startswith("shared/"):
            continue
        if sev == "critical" or alert_sev.get(comp_id) != "critical":
            alert_sev[comp_id] = "critical" if sev == "critical" else "warning"

    out: dict[str, SharedState] = {}
    for sid, item in sorted(inv.shared.items()):
        nid = f"shared/{sid}"
        if not getattr(item, "enabled", True):
            out[nid] = SharedState("disabled", "switch", "switched off in shared.yaml")
            continue
        if nid in alert_sev:
            out[nid] = SharedState(alert_sev[nid], "alert", f"open {alert_sev[nid]} alert on {nid}")
            continue
        direct = _status_of(comp_states.get(nid))
        if direct in _REAL:
            out[nid] = SharedState(direct, "check", "own status check")
            continue
        if sid in up:
            ok = up[sid] >= 1
            out[nid] = SharedState("healthy" if ok else "critical", "check", f"{item.kind} check {'up' if ok else 'down'}")
            continue
        if sid in not_ready:
            out[nid] = SharedState("no_data", "not_ready", not_ready[sid])
            continue
        deps = dependents(inv, sid)
        known = [s for s in (_status_of(comp_states.get(c)) for c in deps) if s in _REAL]
        if not known:
            why = f"no check for {item.kind} and no component that uses it has data" if deps else f"no check for {item.kind} and no component lists it in depends_on"
            out[nid] = SharedState("no_data", "none", why)
            continue
        crit = sum(1 for s in known if s == "critical")
        warn = sum(1 for s in known if s == "warning")
        if len(known) >= 2 and crit * 2 >= len(known):
            status = "critical"
        elif crit or warn:
            status = "warning"
        else:
            status = "healthy"
        out[nid] = SharedState(status, "derived", f"from {len(known)} components that use it ({crit} critical, {warn} warning)")
    return out


def read_shared_checks(metrics: Any) -> tuple[dict[str, float], dict[str, str]]:
    """``(up, not_ready)`` per shared id from the LDAP/SSO check metrics. Raises StoreUnavailable."""
    from sentinel.stores.metrics import call_instant_by_name

    res = call_instant_by_name(metrics, [*UP_METRICS, NOT_READY_METRIC])
    up: dict[str, float] = {}
    for name in UP_METRICS:
        for s in res.get(name, []) or []:
            sid = s.labels.get("shared_id")
            if sid:
                up[sid] = min(up.get(sid, 1.0), float(s.value))
    not_ready: dict[str, str] = {}
    for s in res.get(NOT_READY_METRIC, []) or []:
        sid = s.labels.get("shared_id")
        if sid and float(s.value) >= 1:
            not_ready[sid] = str(getattr(s, "reason", None) or s.labels.get("state") or "check could not run")
    return up, not_ready
