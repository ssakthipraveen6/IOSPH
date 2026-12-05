from datetime import datetime, timedelta, timezone
import pytest

from sentinel.health.rollup import ComponentState, app_status, mark_stale
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component


def st(status, last_seen=None, reason=None):
    return ComponentState(component_id="", status=status, last_seen=last_seen, reason=reason)


@pytest.fixture
def now():
    return datetime(2026, 11, 29, 10, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def inv():
    comps = [
        Component(id="vip", kind="avi_vs", name="VIP", owner_group="net"),
        Component(id="db", kind="database", name="DB", owner_group="dba"),
        Component(id="url", kind="url", name="URL", owner_group="dev"),
    ]
    app = AppFile(app="jenkins", name="Jenkins", owner_group="dev", snow_ci="CI-1", components=comps)
    return Inventory(
        apps={"jenkins": app},
        components={f"jenkins/{c.id}": c for c in comps},
    )


def test_missing_component_is_no_data_not_healthy(inv):
    h = app_status("jenkins", {"jenkins/vip": st("healthy")}, inv)
    assert h.status == "no_data"
    assert h.counts["no_data"] == 2
    assert h.counts["healthy"] == 1


def test_stale_component_becomes_no_data(now):
    states = {"jenkins/db": ComponentState("jenkins/db", "healthy", last_seen=now - timedelta(minutes=6))}
    marked = mark_stale(states, now)
    assert marked["jenkins/db"].status == "no_data"


def test_critical_beats_no_data(inv):
    h = app_status("jenkins", {"jenkins/vip": st("critical")}, inv)
    assert h.status == "critical"
    assert h.worst == ["jenkins/vip"]


def test_all_healthy_is_healthy(inv):
    states = {
        "jenkins/vip": st("healthy"),
        "jenkins/db": st("healthy"),
        "jenkins/url": st("healthy"),
    }
    h = app_status("jenkins", states, inv)
    assert h.status == "healthy"
    assert h.counts["healthy"] == 3


def test_maintenance_does_not_hide_critical(inv):
    states = {
        "jenkins/vip": st("maintenance"),
        "jenkins/db": st("critical"),
        "jenkins/url": st("healthy"),
    }
    h = app_status("jenkins", states, inv)
    assert h.status == "critical"
    assert h.worst == ["jenkins/db"]
