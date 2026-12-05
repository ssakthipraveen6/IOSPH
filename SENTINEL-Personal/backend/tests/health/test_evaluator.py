from datetime import datetime, timezone
import pytest

from sentinel.health.evaluator import evaluate
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component
from sentinel.stores.metrics import Sample


class FakeMetrics:
    def __init__(self, responses: dict[str, list[Sample]]):
        self.responses = responses

    def instant(self, query: str) -> list[Sample]:
        for key, samples in self.responses.items():
            if key in query:
                return samples
        return []


def make_inv(*components: Component) -> Inventory:
    app = AppFile(app="jenkins", name="Jenkins", owner_group="dev", snow_ci="CI-1", components=list(components))
    return Inventory(apps={"jenkins": app}, components={f"jenkins/{c.id}": c for c in components})


NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def test_server_disk_warning_and_critical():
    inv = make_inv(Component(id="s1", kind="server", name="S1", owner_group="dev", hosts=["h1"]))
    m_warn = FakeMetrics({"disk": [Sample({"sentinel_component": "jenkins/s1"}, 88.0, NOW)]})
    assert evaluate(inv, m_warn, NOW)["jenkins/s1"].status == "warning"
    m_crit = FakeMetrics({"disk": [Sample({"sentinel_component": "jenkins/s1"}, 96.0, NOW)]})
    assert evaluate(inv, m_crit, NOW)["jenkins/s1"].status == "critical"


def test_database_connections_and_down():
    inv = make_inv(Component(id="db", kind="database", name="DB", owner_group="dba"))
    m_warn = FakeMetrics(
        {
            "db_up": [Sample({"sentinel_component": "jenkins/db"}, 1.0, NOW)],
            "db_connections_ratio": [Sample({"sentinel_component": "jenkins/db"}, 0.85, NOW)],
        }
    )
    assert evaluate(inv, m_warn, NOW)["jenkins/db"].status == "warning"
    m_crit = FakeMetrics({"db_up": [Sample({"sentinel_component": "jenkins/db"}, 0.0, NOW)]})
    assert evaluate(inv, m_crit, NOW)["jenkins/db"].status == "critical"


def test_avi_vs_degraded_and_down():
    inv = make_inv(Component(id="vip", kind="avi_vs", name="VIP", owner_group="net"))
    m_warn = FakeMetrics(
        {
            "avi_vs_up": [Sample({"sentinel_component": "jenkins/vip"}, 1.0, NOW)],
            "avi_pool_members_up": [Sample({"sentinel_component": "jenkins/vip"}, 1.0, NOW)],
            "avi_pool_members_total": [Sample({"sentinel_component": "jenkins/vip"}, 2.0, NOW)],
        }
    )
    assert evaluate(inv, m_warn, NOW)["jenkins/vip"].status == "warning"
    m_crit = FakeMetrics({"avi_vs_up": [Sample({"sentinel_component": "jenkins/vip"}, 0.0, NOW)]})
    assert evaluate(inv, m_crit, NOW)["jenkins/vip"].status == "critical"


def test_url_cert_under_14_and_under_3():
    inv = make_inv(Component(id="url", kind="url", name="URL", owner_group="dev"))
    m_warn = FakeMetrics(
        {
            "url_up": [Sample({"sentinel_component": "jenkins/url"}, 1.0, NOW)],
            "url_cert_days_left": [Sample({"sentinel_component": "jenkins/url"}, 10.0, NOW)],
        }
    )
    assert evaluate(inv, m_warn, NOW)["jenkins/url"].status == "warning"
    m_crit = FakeMetrics(
        {
            "url_up": [Sample({"sentinel_component": "jenkins/url"}, 1.0, NOW)],
            "url_cert_days_left": [Sample({"sentinel_component": "jenkins/url"}, 2.0, NOW)],
        }
    )
    assert evaluate(inv, m_crit, NOW)["jenkins/url"].status == "critical"


def test_nas_used_warning_and_critical():
    inv = make_inv(Component(id="nas", kind="nas_share", name="NAS", owner_group="st"))
    m_warn = FakeMetrics({"nas_used_pct": [Sample({"sentinel_component": "jenkins/nas"}, 87.0, NOW)]})
    assert evaluate(inv, m_warn, NOW)["jenkins/nas"].status == "warning"
    m_crit = FakeMetrics({"nas_used_pct": [Sample({"sentinel_component": "jenkins/nas"}, 97.0, NOW)]})
    assert evaluate(inv, m_crit, NOW)["jenkins/nas"].status == "critical"


def test_custom_check_warning_and_critical():
    inv = make_inv(Component(id="chk", kind="custom_check", name="Chk", owner_group="dev"))
    m_warn = FakeMetrics({"custom_check_status": [Sample({"sentinel_component": "jenkins/chk"}, 1.0, NOW)]})
    assert evaluate(inv, m_warn, NOW)["jenkins/chk"].status == "warning"
    m_crit = FakeMetrics({"custom_check_status": [Sample({"sentinel_component": "jenkins/chk"}, 2.0, NOW)]})
    assert evaluate(inv, m_crit, NOW)["jenkins/chk"].status == "critical"


def test_maintenance_window_sets_maintenance():
    inv = make_inv(Component(id="s1", kind="server", name="S1", owner_group="dev", hosts=["h1"]))
    m_warn = FakeMetrics({"disk": [Sample({"sentinel_component": "jenkins/s1"}, 88.0, NOW)]})
    res = evaluate(inv, m_warn, NOW, maintenance_components={"jenkins/s1"})
    assert res["jenkins/s1"].status == "maintenance"
