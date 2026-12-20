"""Switch resolver for SENTINEL.

Answers ``is_on(kind, key) -> bool`` for every kind of monitored thing:
apps, components, node groups, checks, log rules, signals, log patterns,
views, collectors, jobs and correlation rules.

Rules
-----
- Off anywhere means off.  If the app is off, everything in it is off
  (source="parent").
- The YAML ``enabled: false`` wins over an admin "on".  An admin can switch
  something off, but cannot enable what Git says is off.
- A ``paused_until`` in the future means off with source="pause".  Once that
  time passes the item is on again without anyone acting.
- Views, collectors, jobs and correlation rules have no YAML definition.
  They are on by default and can be switched off by the admin only.
- An unknown key is on (source="default").
"""

from __future__ import annotations

import threading
import time
import weakref
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy.orm import Session

from sentinel.audit import record
from sentinel.inventory.loader import Inventory
from sentinel.settings_store import SettingRow

# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------

SwitchKind = Literal[
    "app",
    "component",
    "group",
    "check",
    "log_rule",
    "signal",
    "log_pattern",
    "view",
    "collector",
    "job",
    "correlation_rule",
]

_YAML_KINDS: frozenset[str] = frozenset(
    {"app", "component", "group", "check", "log_rule", "signal", "log_pattern"}
)
_SETTINGS_SECTION = "switches"

# The admin switch entries are read on almost every API call. They are cached per
# database engine for a few seconds; a change saved in this process clears the
# cache at once, and the other site's process sees it within the TTL.
ADMIN_CACHE_TTL_S = 10.0
_admin_cache: "weakref.WeakKeyDictionary[Any, tuple[float, dict]]" = weakref.WeakKeyDictionary()
_admin_cache_lock = threading.Lock()


def invalidate_switch_cache() -> None:
    """Forget the cached admin switch entries (called after every save)."""
    with _admin_cache_lock:
        _admin_cache.clear()
    from sentinel.api.cache import invalidate_view_cache

    invalidate_view_cache()


def _admin_entries(session: Session) -> dict:
    bind = session.get_bind()
    with _admin_cache_lock:
        hit = _admin_cache.get(bind)
    if hit is not None and time.monotonic() - hit[0] < ADMIN_CACHE_TTL_S:
        return hit[1]
    row = session.get(SettingRow, _SETTINGS_SECTION)
    data = dict(row.data) if row is not None and row.data else {}
    with _admin_cache_lock:
        _admin_cache[bind] = (time.monotonic(), data)
    return data


class SwitchState:
    """The resolved on/off state for one switch key."""

    __slots__ = ("on", "source", "by", "at", "reason", "until")

    def __init__(
        self,
        on: bool,
        source: Literal["yaml", "admin", "pause", "parent", "default"],
        by: str | None = None,
        at: datetime | None = None,
        reason: str | None = None,
        until: datetime | None = None,
    ) -> None:
        self.on = on
        self.source = source
        self.by = by
        self.at = at
        self.reason = reason
        self.until = until

    def __repr__(self) -> str:  # pragma: no cover
        return f"SwitchState(on={self.on!r}, source={self.source!r})"


_DEFAULT_ON = SwitchState(on=True, source="default")
_PARENT_OFF = SwitchState(on=False, source="parent")


# ---------------------------------------------------------------------------
# Switches resolver
# ---------------------------------------------------------------------------

_LEGACY_VIEW_PARENTS: dict[str, tuple[str, ...]] = {
    "estate": ("dependencies",),
    "problems": ("impact", "incidents", "issues"),
    "actions": ("approvals", "fix-actions"),
    "infrastructure": ("infra-health",),
    "apps": ("catalog",),
    "tracing": ("services", "traces"),
    "metrics": ("dashboards",),
    "management": ("scorecard", "slos"),
    "reports": ("excel-dashboards",),
    "settings": ("features",),
}

_LEGACY_TO_NEW_VIEW: dict[str, str] = {
    old: new for new, olds in _LEGACY_VIEW_PARENTS.items() for old in olds
}


class Switches:
    """Resolved switch states for the current request or worker tick."""

    def __init__(
        self,
        yaml_states: dict[str, SwitchState] | None,
        admin_states: dict[str, SwitchState],
        inventory: Inventory,
        now: datetime,
    ) -> None:
        if not yaml_states and (inventory.apps or getattr(inventory, "shared", None)):
            yaml_states = _yaml_states_from_inventory(inventory, now)
        self._yaml = yaml_states or {}
        self._admin = admin_states
        self._inventory = inventory
        self._now = now
        self._cache: dict[tuple[str, str], SwitchState] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def is_on(self, kind: str, key: str) -> bool:
        return self.state(kind, key).on

    def state(self, kind: str, key: str) -> SwitchState:
        cache_key = (kind, key)
        if cache_key in self._cache:
            return self._cache[cache_key]
        result = self._resolve(kind, key)
        if kind == "view" and result.on:
            if key in _LEGACY_TO_NEW_VIEW:
                mapped = self._resolve("view", _LEGACY_TO_NEW_VIEW[key])
                if not mapped.on:
                    result = mapped
            for legacy in _LEGACY_VIEW_PARENTS.get(key, ()):
                legacy_st = self._resolve("view", legacy)
                if not legacy_st.on:
                    result = legacy_st
                    break
        self._cache[cache_key] = result
        return result

    # ------------------------------------------------------------------
    # Internal resolution
    # ------------------------------------------------------------------

    def _resolve(self, kind: str, key: str) -> SwitchState:
        # 1. Check if a parent is off (propagates down)
        parent_state = self._parent_state(kind, key)
        if parent_state is not None and not parent_state.on:
            return _PARENT_OFF

        # 2. YAML state (yaml enabled/paused_until)
        yaml_state = self._yaml.get(f"{kind}:{key}")

        # 3. Admin override from DB
        admin_entry = self._admin.get(f"{kind}:{key}")

        # Apply: YAML off always wins over admin on
        if yaml_state is not None and not yaml_state.on:
            return yaml_state  # source="yaml" or source="pause"

        # Admin override (if any): can switch off, but not override yaml-off
        if admin_entry is not None and not admin_entry.on:
            return admin_entry  # source="admin" or source="pause"

        # Both agree it's on (or no data) → on
        if yaml_state is not None:
            return yaml_state  # source="yaml" on=True
        if admin_entry is not None:
            return admin_entry  # source="admin" on=True
        return _DEFAULT_ON

    def _parent_state(self, kind: str, key: str) -> SwitchState | None:
        """Return the parent's state if this kind has a parent in the inventory."""
        if kind in {"component", "group", "signal", "log_pattern", "check", "log_rule"}:
            # Key is "<app>/<rest>" — parent is the app
            if "/" in key:
                app_id = key.split("/")[0]
                return self.state("app", app_id)
        return None


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _yaml_state_for(enabled: bool, paused_until: datetime | None, reason: str | None, now: datetime) -> SwitchState:
    """Convert YAML enabled/paused_until into a SwitchState."""
    if paused_until is not None and paused_until > now:
        return SwitchState(on=False, source="pause", reason=reason, until=paused_until)
    if not enabled:
        return SwitchState(on=False, source="yaml", reason=reason)
    return SwitchState(on=True, source="yaml", reason=reason)


def _admin_state_from_entry(entry: dict, now: datetime) -> SwitchState:
    """Convert a DB-stored admin switch entry into a SwitchState."""
    on = bool(entry.get("on", True))
    by = entry.get("by")
    reason = entry.get("reason")
    at_raw = entry.get("at")
    at = _parse_datetime(at_raw) if isinstance(at_raw, str) else at_raw
    until = _parse_datetime(entry.get("until")) if isinstance(entry.get("until"), str) else entry.get("until")

    # Admin pause: until in future → off with source="pause"
    if until is not None and until > now:
        return SwitchState(on=False, source="pause", by=by, at=at, reason=reason, until=until)
    if until is not None and not on:
        # The pause is over: the item is on again without anyone acting.
        return SwitchState(on=True, source="admin", by=by, at=at, reason=None, until=until)
    return SwitchState(on=on, source="admin", by=by, at=at, reason=reason, until=until)


def _yaml_states_from_inventory(inventory: Inventory, now: datetime) -> dict[str, SwitchState]:
    yaml_states: dict[str, SwitchState] = {}
    for app_id, app in inventory.apps.items():
        yaml_states[f"app:{app_id}"] = _yaml_state_for(app.enabled, app.paused_until, app.reason, now)
        for comp in app.components:
            yaml_states[f"component:{app_id}/{comp.id}"] = _yaml_state_for(
                comp.enabled, comp.paused_until, comp.reason, now
            )
        for group in app.node_groups:
            yaml_states[f"group:{app_id}/{group.id}"] = _yaml_state_for(
                group.enabled, group.paused_until, group.reason, now
            )
        for sig_id, sig in app.signals.items():
            if sig.enabled is not None:
                yaml_states[f"signal:{app_id}/{sig_id}"] = _yaml_state_for(
                    sig.enabled,
                    sig.paused_until if hasattr(sig, "paused_until") else None,
                    sig.reason if hasattr(sig, "reason") else None,
                    now,
                )
        for lp_id, lp in app.log_patterns.items():
            if lp.enabled is not None:
                yaml_states[f"log_pattern:{app_id}/{lp_id}"] = _yaml_state_for(
                    lp.enabled,
                    lp.paused_until if hasattr(lp, "paused_until") else None,
                    lp.reason if hasattr(lp, "reason") else None,
                    now,
                )
        for log_rule in app.log_rules:
            yaml_states[f"log_rule:{app_id}/{log_rule.source}"] = _yaml_state_for(
                log_rule.enabled, log_rule.paused_until, log_rule.reason, now
            )
    for item_id, item in getattr(inventory, "shared", {}).items():
        yaml_states[f"shared:{item_id}"] = _yaml_state_for(item.enabled, item.paused_until, item.reason, now)
    return yaml_states


def switches_for(session: Session, inventory: Inventory, now: datetime) -> Switches:
    """Build a Switches resolver from inventory YAML and admin DB overrides."""
    yaml_states = _yaml_states_from_inventory(inventory, now)

    # --- Admin overrides from settings table ---
    admin_states: dict[str, SwitchState] = {}
    for compound_key, entry in _admin_entries(session).items():
        if isinstance(entry, dict):
            admin_states[compound_key] = _admin_state_from_entry(entry, now)

    return Switches(yaml_states, admin_states, inventory, now)


def switches_for_request(request: object) -> Switches:
    """Resolve and cache Switches on ``request.state`` for the duration of a request."""
    state = getattr(request, "state", None)
    if state is not None:
        cached = getattr(state, "switches", None)
        if cached is not None:
            return cached
    app = getattr(request, "app")
    session_factory = app.state.session_factory
    inventory = app.state.inventory_store.current
    with session_factory() as s:
        sw = switches_for(s, inventory, datetime.now(timezone.utc))
    if state is not None:
        state.switches = sw
    return sw


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def save_switch(
    session: Session,
    kind: str,
    key: str,
    on: bool,
    by: str,
    reason: str | None,
    until: datetime | None,
) -> None:
    """Persist an admin switch change and write an audit row.

    Reads the existing ``switches`` section from the settings table, merges
    the new entry, writes it back, and appends an audit event.
    """
    row = session.get(SettingRow, _SETTINGS_SECTION)
    if row is None:
        old_data: dict = {}
        row = SettingRow(section=_SETTINGS_SECTION, data={})
        session.add(row)
    else:
        old_data = dict(row.data)

    compound_key = f"{kind}:{key}"
    now = datetime.now(timezone.utc)
    entry = {
        "on": on,
        "by": by,
        "at": now.isoformat(),
        "reason": reason,
        "until": until.isoformat() if until is not None else None,
    }

    new_data = dict(old_data)
    new_data[compound_key] = entry
    row.data = new_data
    session.commit()
    invalidate_switch_cache()

    record(
        session=session,
        actor=by,
        action="switch.set",
        target=compound_key,
        detail={"old": old_data.get(compound_key), "new": entry},
    )
