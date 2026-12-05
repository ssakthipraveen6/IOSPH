from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from sentinel.inventory.loader import Inventory

Status = Literal["healthy", "warning", "critical", "no_data", "maintenance", "disabled"]

SEVERITY_ORDER: dict[Status, int] = {
    "critical": 4,
    "no_data": 3,
    "warning": 2,
    "maintenance": 1,
    "healthy": 0,
    "disabled": -1,
}


# Codes written to sentinel_component_status by the evaluator (see health/evaluator.py).
CODE_TO_STATUS: dict[int, Status] = {
    0: "healthy",
    1: "warning",
    2: "critical",
    3: "maintenance",
    4: "disabled",
}


@dataclass
class ComponentState:
    """Current health state of a single component."""

    component_id: str
    status: Status
    last_seen: datetime | None = None
    reason: str | None = None


@dataclass
class AppHealth:
    """Aggregated health summary for an application."""

    app_id: str
    status: Status
    counts: dict[Status, int]
    worst: list[str]


def mark_stale(
    states: dict[str, ComponentState],
    now: datetime,
    stale_after: timedelta = timedelta(minutes=5),
) -> dict[str, ComponentState]:
    """Return a copy of states where stale components are marked no_data."""
    result: dict[str, ComponentState] = {}
    for cid, state in states.items():
        if state.last_seen is None or (now - state.last_seen) > stale_after:
            result[cid] = ComponentState(
                component_id=cid,
                status="no_data",
                last_seen=state.last_seen,
                reason=state.reason or "data stale",
            )
        else:
            result[cid] = state
    return result


def app_status(
    app_id: str,
    states: dict[str, ComponentState],
    inventory: Inventory,
    switches: Any = None,
) -> AppHealth:
    """Compute rolled-up application health from component states."""
    counts: dict[Status, int] = {
        "healthy": 0,
        "warning": 0,
        "critical": 0,
        "no_data": 0,
        "maintenance": 0,
        "disabled": 0,
    }
    app_file = inventory.apps.get(app_id)
    if switches is not None and not switches.is_on("app", app_id):
        if app_file is not None:
            counts["disabled"] = len(app_file.components)
        return AppHealth(app_id=app_id, status="disabled", counts=counts, worst=[])
    if app_file is not None and not app_file.enabled:
        counts["disabled"] = len(app_file.components)
        return AppHealth(app_id=app_id, status="disabled", counts=counts, worst=[])
    if app_file is None or not app_file.components:
        return AppHealth(app_id=app_id, status="no_data", counts=counts, worst=[])

    worst_status: Status = "healthy"
    by_status: dict[Status, list[str]] = {s: [] for s in counts}

    for comp in app_file.components:
        cid = f"{app_id}/{comp.id}"
        if (switches is not None and not switches.is_on("component", cid)) or not comp.enabled:
            counts["disabled"] += 1
            by_status["disabled"].append(cid)
            continue
        st = states.get(cid)
        status: Status = st.status if st is not None else "no_data"
        if status == "disabled":
            counts["disabled"] += 1
            by_status["disabled"].append(cid)
            continue
        counts[status] += 1
        by_status[status].append(cid)
        if SEVERITY_ORDER[status] > SEVERITY_ORDER[worst_status]:
            worst_status = status

    if counts["disabled"] and counts["disabled"] == len(app_file.components):
        # Every component is switched off: the app is off too, never "healthy".
        return AppHealth(app_id=app_id, status="disabled", counts=counts, worst=[])
    return AppHealth(
        app_id=app_id,
        status=worst_status,
        counts=counts,
        worst=by_status[worst_status][:3],
    )


def off_reason(switches: Any, kind: str, key: str) -> str:
    st = switches.state(kind, key)
    if st.source == "parent":
        return "Switched off (its application is off)"
    if st.source == "pause" and st.until is not None:
        return f"Paused until {st.until.isoformat().replace('+00:00', 'Z')}" + (f": {st.reason}" if st.reason else "")
    who = f" by {st.by}" if st.by else (" in YAML" if st.source == "yaml" else "")
    return f"Switched off{who}" + (f": {st.reason}" if st.reason else "")


def apply_switches(
    states: dict[str, ComponentState],
    inventory: Inventory,
    switches: Any,
) -> dict[str, ComponentState]:
    """Mark every component that is switched off (itself, its app, YAML or a pause) as disabled.

    The evaluator writes the same result on its next run; doing it here makes an admin's
    switch show on every screen at once instead of a minute later.
    """
    if switches is None:
        return states
    out = dict(states)
    for cid, comp in inventory.components.items():
        app_id = cid.split("/", 1)[0]
        app_file = inventory.apps.get(app_id)
        app_off = app_file is not None and not app_file.enabled
        if app_off or not comp.enabled or not switches.is_on("component", cid):
            prev = states.get(cid)
            out[cid] = ComponentState(
                component_id=cid,
                status="disabled",
                last_seen=prev.last_seen if prev else None,
                reason=off_reason(switches, "app", app_id) if (app_off or not switches.is_on("app", app_id))
                else off_reason(switches, "component", cid),
            )
        elif cid in states and states[cid].status == "disabled":
            # Switched back on: the last written "disabled" is out of date until the next run.
            out[cid] = ComponentState(component_id=cid, status="no_data", last_seen=None, reason="Waiting for the first check after switching on")
    return out
