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


def test_unfilled_component_is_left_out_not_no_data():
    """A FILL-... URL (e.g. a second Nexus IQ node not filled in) does not turn its app red (20 Dec)."""
    from datetime import datetime, timezone

    from sentinel.health.evaluator import evaluate as evaluate_health
    from sentinel.inventory.loader import Inventory
    from sentinel.inventory.models import AppFile, Component
    from sentinel.stores.metrics import Sample

    ok = Component(id="url", kind="url", name="U", owner_group="o", hosts=["https://iq.corp"])
    todo = Component(id="node-2", kind="url", name="N2", owner_group="o", hosts=["FILL-https://iq-n2"])
    app = AppFile(app="iq", name="IQ", owner_group="o", snow_ci="CI", components=[ok, todo])
    inv = Inventory(apps={"iq": app}, components={"iq/url": ok, "iq/node-2": todo})
    now = datetime(2026, 12, 20, tzinfo=timezone.utc)

    class M:
        def instant(self, q, extra_filters=None):
            return [Sample({"sentinel_component": "iq/url"}, 1.0, now, "url_up")] if "url_up" in q else []

    states = evaluate_health(inv, M(), now)
    assert states["iq/node-2"].status == "disabled"
    assert "FILL" in (states["iq/node-2"].reason or "")
    assert states["iq/url"].status == "healthy"
