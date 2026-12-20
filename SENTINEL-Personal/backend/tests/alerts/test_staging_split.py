"""A staging target polled by the prod install alerts on its own staging component, not as the
prod app (20 Dec round 6). The alert job also gives the engine the inventory, so owner team
e-mails from teams.yaml are used."""
from datetime import datetime, timedelta, timezone

from sentinel.alerts.engine import AlertEngine
from sentinel.alerts.rules import AlertRule
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component
from sentinel.stores.metrics import Sample

T0 = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _inv() -> Inventory:
    url = Component(id="url", kind="url", name="Prod", owner_group="devops", hosts=["https://j.corp"])
    stg = Component(id="stg-url", kind="url", name="STG", owner_group="devops", env="staging", hosts=["https://j-stg.corp"])
    app = AppFile(app="jenkins", name="Jenkins", owner_group="devops", snow_ci="CI-J", components=[url, stg])
    return Inventory(apps={"jenkins": app}, components={"jenkins/url": url, "jenkins/stg-url": stg})


class _Metrics:
    def __init__(self):
        self.series: list[Sample] = []

    def instant(self, query, extra_filters=None):
        return [s for s in self.series if s.name == query]


RULE = AlertRule(id="jnk-controller-down", name="Controller down", kind="threshold", query="jenkins_controller_up",
                 op="<", threshold=1, for_s=0, severity="critical", scope={"app": "jenkins"})


def _engine(m):
    sent = []
    e = AlertEngine([RULE], m, send_fn=lambda a, r: sent.append(a), resolving_s=0)
    e.inventory = _inv()
    return e, sent


def test_staging_series_down_alerts_on_the_staging_component_only():
    m = _Metrics()
    m.series = [
        Sample({"sentinel_app": "jenkins", "controller": "aps-1"}, 1.0, T0, "jenkins_controller_up"),
        Sample({"sentinel_app": "jenkins", "controller": "stg-1", "sentinel_component": "jenkins/stg-url"}, 0.0, T0,
               "jenkins_controller_up"),
    ]
    e, sent = _engine(m)
    e.tick(T0)
    assert [a.component_id for a in e.firing_alerts()] == ["jenkins/stg-url"]
    assert [a.component_id for a in sent] == ["jenkins/stg-url"]


def test_prod_series_down_still_alerts_on_the_app_and_staging_alert_resolves():
    m = _Metrics()
    m.series = [Sample({"sentinel_app": "jenkins", "controller": "stg-1", "sentinel_component": "jenkins/stg-url"}, 0.0,
                       T0, "jenkins_controller_up")]
    e, _ = _engine(m)
    e.tick(T0)
    m.series = [Sample({"sentinel_app": "jenkins", "controller": "aps-1"}, 0.0, T0, "jenkins_controller_up")]
    e.tick(T0 + timedelta(minutes=1))
    e.tick(T0 + timedelta(minutes=2))
    assert sorted(a.component_id for a in e.firing_alerts()) == ["jenkins"]


def test_same_env_component_label_keeps_the_app_alert():
    """sentinel_component on a prod component (e.g. Avi VIP) does not split the alert."""
    m = _Metrics()
    m.series = [Sample({"sentinel_app": "jenkins", "sentinel_component": "jenkins/url"}, 0.0, T0, "jenkins_controller_up")]
    e, _ = _engine(m)
    e.tick(T0)
    assert [a.component_id for a in e.firing_alerts()] == ["jenkins"]


def test_alert_job_gives_the_engine_the_inventory():
    import inspect

    from sentinel.jobs import registry

    assert "engine.inventory = ctx.inventory_store.current" in inspect.getsource(registry._alerts)
