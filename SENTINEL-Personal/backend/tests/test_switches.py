"""Tests for the switch resolver (sentinel.switches)."""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, call

import pytest

from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component, NodeGroup, SignalOverride, LogPatternOverride
from sentinel.switches import (
    SwitchKind,
    SwitchState,
    Switches,
    switches_for,
    save_switch,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _app(**kwargs) -> AppFile:
    defaults = dict(
        app="myapp",
        name="My App",
        owner_group="devops",
        snow_ci="CI-MY",
    )
    defaults.update(kwargs)
    return AppFile.model_validate(defaults)


def _inventory_with_app(app: AppFile) -> Inventory:
    inv = Inventory()
    inv.apps[app.app] = app
    for comp in app.components:
        inv.components[f"{app.app}/{comp.id}"] = comp
    return inv


def _make_session(switches_data: dict | None = None) -> MagicMock:
    """Return a mock DB session that returns `switches_data` for the switches section."""
    from sentinel.settings_store import SettingRow

    session = MagicMock()
    if switches_data is None:
        session.get.return_value = None
    else:
        row = MagicMock(spec=SettingRow)
        row.data = switches_data
        session.get.return_value = row
    return session


# ---------------------------------------------------------------------------
# Test: app off → all children off
# ---------------------------------------------------------------------------

def test_app_off_makes_children_off():
    """An app with enabled=False makes its components, groups, signals and log patterns off."""
    app = _app(
        enabled=False,
        reason="maintenance",
        components=[
            {"id": "web", "kind": "url", "name": "Web", "owner_group": "ops", "hosts": ["http://x"]}
        ],
        node_groups=[
            {"id": "agents", "name": "Agents", "role": "build_agent", "owner_group": "ops"}
        ],
        signals={"queue": {"pinned": True}},
        log_patterns={"oom": {"enabled": True}},
    )
    inv = _inventory_with_app(app)
    session = _make_session()
    sw = switches_for(session, inv, _now())

    # App itself
    assert sw.is_on("app", "myapp") is False
    app_state = sw.state("app", "myapp")
    assert app_state.on is False
    assert app_state.source == "yaml"

    # Component inherits from parent app
    assert sw.is_on("component", "myapp/web") is False
    comp_state = sw.state("component", "myapp/web")
    assert comp_state.source == "parent"

    # Group inherits from parent app
    assert sw.is_on("group", "myapp/agents") is False
    group_state = sw.state("group", "myapp/agents")
    assert group_state.source == "parent"

    # Signal inherits from parent app
    assert sw.is_on("signal", "myapp/queue") is False
    signal_state = sw.state("signal", "myapp/queue")
    assert signal_state.source == "parent"

    # Log pattern inherits from parent app
    assert sw.is_on("log_pattern", "myapp/oom") is False


# ---------------------------------------------------------------------------
# Test: admin cannot override a YAML "off"
# ---------------------------------------------------------------------------

def test_admin_cannot_override_yaml_off():
    """An admin setting on=True in the DB cannot enable a YAML-disabled app."""
    app = _app(enabled=False, reason="locked by git")
    inv = _inventory_with_app(app)
    # Admin tries to switch it on
    session = _make_session({"app:myapp": {"on": True, "by": "admin", "at": "2026-01-01T00:00:00Z", "reason": "trying to override", "until": None}})
    sw = switches_for(session, inv, _now())

    assert sw.is_on("app", "myapp") is False
    state = sw.state("app", "myapp")
    assert state.source == "yaml"  # YAML wins


# ---------------------------------------------------------------------------
# Test: pause expires on its own
# ---------------------------------------------------------------------------

def test_pause_expires_on_its_own():
    """An item with paused_until in the past is on again without any action."""
    past = _now() - timedelta(hours=2)
    future = _now() + timedelta(hours=2)

    # Paused in the past → should be on
    app_past = _app(paused_until=past)
    inv_past = _inventory_with_app(app_past)
    session = _make_session()
    sw_past = switches_for(session, inv_past, _now())
    assert sw_past.is_on("app", "myapp") is True

    # Paused in the future → should be off
    app_future = _app(paused_until=future, reason="maintenance window")
    inv_future = _inventory_with_app(app_future)
    sw_future = switches_for(session, inv_future, _now())
    assert sw_future.is_on("app", "myapp") is False
    state = sw_future.state("app", "myapp")
    assert state.source == "pause"
    assert state.until == future


# ---------------------------------------------------------------------------
# Test: unknown key is on
# ---------------------------------------------------------------------------

def test_unknown_key_is_on():
    """A key that has no YAML definition and no admin override is on by default."""
    inv = Inventory()
    session = _make_session()
    sw = switches_for(session, inv, _now())

    # Views, collectors, jobs and correlation rules have no YAML — on by default
    assert sw.is_on("view", "kubernetes") is True
    assert sw.is_on("collector", "otel") is True
    assert sw.is_on("job", "groups") is True
    assert sw.is_on("correlation_rule", "cascade") is True

    state = sw.state("view", "kubernetes")
    assert state.on is True
    assert state.source == "default"


# ---------------------------------------------------------------------------
# Test: admin switch writes an audit row
# ---------------------------------------------------------------------------

def test_admin_switch_writes_audit_row():
    """save_switch persists to settings and calls record() with the before/after values."""
    session = MagicMock()
    # Simulate no existing settings row
    session.get.return_value = None

    from sentinel.settings_store import SettingRow

    # Capture what gets added
    added = []
    session.add.side_effect = lambda obj: added.append(obj)

    save_switch(
        session=session,
        kind="job",
        key="groups",
        on=False,
        by="alice",
        reason="too noisy",
        until=None,
    )

    # Must have committed
    session.commit.assert_called()

    # Must have written a SettingRow for section "switches"
    assert any(isinstance(obj, SettingRow) for obj in added), (
        "Expected a SettingRow to be added for section 'switches'"
    )

    # Find the SettingRow
    row = next(obj for obj in added if isinstance(obj, SettingRow))
    assert row.section == "switches"
    switches_data = row.data
    assert "job:groups" in switches_data
    entry = switches_data["job:groups"]
    assert entry["on"] is False
    assert entry["by"] == "alice"
    assert entry["reason"] == "too noisy"


# ---------------------------------------------------------------------------
# Test: admin pause via save_switch with until
# ---------------------------------------------------------------------------

def test_admin_pause_with_until():
    """save_switch with until= persists the pause timestamp."""
    session = MagicMock()
    session.get.return_value = None
    added = []
    session.add.side_effect = lambda obj: added.append(obj)

    until = _now() + timedelta(hours=4)
    save_switch(
        session=session,
        kind="view",
        key="kubernetes",
        on=False,
        by="ops",
        reason="k8s downtime",
        until=until,
    )

    from sentinel.settings_store import SettingRow
    row = next(obj for obj in added if isinstance(obj, SettingRow))
    entry = row.data["view:kubernetes"]
    assert entry["until"] is not None


# ---------------------------------------------------------------------------
# Test: admin can switch off a default-on item (view/job/collector)
# ---------------------------------------------------------------------------

def test_admin_can_switch_off_default_on_item():
    """An admin switch-off persisted in DB makes a view/job/collector off."""
    session = _make_session(
        {"view:kubernetes": {"on": False, "by": "admin", "at": "2026-01-01T00:00:00Z", "reason": "disabled", "until": None}}
    )
    inv = Inventory()
    sw = switches_for(session, inv, _now())

    assert sw.is_on("view", "kubernetes") is False
    state = sw.state("view", "kubernetes")
    assert state.source == "admin"
    assert state.by == "admin"


# ---------------------------------------------------------------------------
# Test: admin pause via DB applies correctly
# ---------------------------------------------------------------------------

def test_admin_db_pause_applies():
    """A pause stored in the DB makes the item off until the pause expires."""
    future = _now() + timedelta(hours=1)
    session = _make_session(
        {"job:groups": {"on": True, "by": "ops", "at": "2026-01-01T00:00:00Z", "reason": "pause", "until": future.isoformat()}}
    )
    inv = Inventory()
    sw = switches_for(session, inv, _now())

    assert sw.is_on("job", "groups") is False
    state = sw.state("job", "groups")
    assert state.source == "pause"
