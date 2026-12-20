from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from sentinel.inventory.loader import Inventory

Status = Literal[
    "healthy",
    "degraded",
    "warning",
    "critical",
    "unreachable",
    "stale",
    "unknown",
    "no_data",
    "maintenance",
    "disabled",
]

SEVERITY_ORDER: dict[Status, int] = {
    "critical": 6,
    "unreachable": 5,
    "stale": 4,
    "unknown": 3,
    "no_data": 3,
    "degraded": 2,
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


# Final plan C2: "down" states other than critical. The evaluator writes them as code 2 in
# sentinel_component_status (so SLOs and reports count them as downtime, as agreed on 20 Dec)
# and says which one in sentinel_component_down_kind (0 none, 1 no data, 2 stale, 3 unreachable).
DOWN_KIND_METRIC = "sentinel_component_down_kind"
DOWN_KIND_CODE: dict[str, float] = {"no_data": 1.0, "stale": 2.0, "unreachable": 3.0}
CODE_TO_DOWN_KIND: dict[int, Status] = {1: "no_data", 2: "stale", 3: "unreachable"}
DOWN_KIND_REASON: dict[str, str] = {
    "no_data": "No data received",
    "stale": "Data stopped arriving",
    "unreachable": "Cannot connect (DNS, refused, timeout or TLS)",
}


@dataclass
class ComponentState:
    """Current health state of a single component."""

    component_id: str
    status: Status
    last_seen: datetime | None = None
    reason: str | None = None
    # C2: why a "critical" (code 2) component is down when it is not a failed check:
    # "no_data", "stale" or "unreachable". The status stays "critical" so every rule, SLO and
    # report treats it as down, as before.
    down_kind: str | None = None


@dataclass
class AppHealth:
    """Aggregated health summary for an application."""

    app_id: str
    status: Status
    counts: dict[Status, int]
    worst: list[str]


def refine_down(states: dict[str, "ComponentState"], kind_samples: list[Any]) -> dict[str, "ComponentState"]:
    """Mark a code-2 ("critical") state as no_data / stale / unreachable (``down_kind`` and a
    reason) when the evaluator said so in sentinel_component_down_kind. The status stays
    "critical", so it still counts as down everywhere."""
    kinds: dict[str, Status] = {}
    for smp in kind_samples or []:
        cid = smp.labels.get("sentinel_component")
        try:
            kind = CODE_TO_DOWN_KIND.get(int(smp.value))
        except (TypeError, ValueError):
            kind = None
        if cid and kind:
            kinds[cid] = kind
    if not kinds:
        return states
    out = dict(states)
    for cid, kind in kinds.items():
        st = out.get(cid)
        if st is not None and st.status == "critical":
            out[cid] = ComponentState(component_id=cid, status=st.status, last_seen=st.last_seen,
                                      reason=DOWN_KIND_REASON[kind], down_kind=kind)
    return out


def fetch_down_kinds(metrics: Any, states: dict[str, "ComponentState"], at: datetime | None = None) -> dict[str, "ComponentState"]:
    """Ask for sentinel_component_down_kind only when some component shows code 2; a failed
    query keeps the states as they are (shown as critical, never as healthy)."""
    if not any(st.status == "critical" for st in states.values()):
        return states
    q = f"max by (sentinel_component) ({DOWN_KIND_METRIC})"
    try:
        samples = metrics.instant(q, time=at.timestamp()) if at is not None else metrics.instant(q)
    except Exception:  # noqa: BLE001 - optional detail
        return states
    return refine_down(states, samples)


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
        elif comp.hosts and all("FILL" in str(h).upper() for h in comp.hosts):
            # Address still FILL-...: not set up (the evaluator writes the same), never "no data".
            out[cid] = ComponentState(component_id=cid, status="disabled", last_seen=None,
                                      reason="Not filled in yet (FILL value in the app YAML)")
        elif cid in states and states[cid].status == "disabled":
            # Switched back on: the last written "disabled" is out of date until the next run.
            out[cid] = ComponentState(component_id=cid, status="no_data", last_seen=None, reason="Waiting for the first check after switching on")
    return out
