from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from sentinel.alerts.engine import AlertEngine
from sentinel.alerts.rules import AlertRule
from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.maintenance import MaintenanceWindow
from sentinel.stores.metrics import Sample


class FakeMetrics:
    def __init__(self):
        self.values: dict[str, float | None] = {}

    def instant(self, query: str) -> list[Sample]:
        val = self.values.get(query)
        if val is None:
            return []
        return [Sample({"sentinel_component": "jenkins/db"}, val, datetime.now(timezone.utc))]


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_single_bad_sample_does_not_fire():
    m = FakeMetrics()
    rule = AlertRule("r1", "High CPU", "threshold", "cpu", ">", 90.0, for_s=240, severity="critical", scope={"component": "jenkins/db"}, notify=["ops@corp"])
    outbox = []
    eng = AlertEngine([rule], m, send_fn=lambda a, r: outbox.append((a, r)))
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    for i, val in enumerate([95.0, 10.0, 10.0]):
        m.values["cpu"] = val
        eng.tick(t0 + timedelta(seconds=60 * i))
    assert eng.firing_alerts() == []
    assert outbox == []


def test_fires_after_for_duration_and_clears_after_5_minutes_ok():
    m = FakeMetrics()
    rule = AlertRule("r1", "High CPU", "threshold", "cpu", ">", 90.0, for_s=240, severity="critical", scope={"component": "jenkins/db"}, notify=["ops@corp"])
    outbox = []
    eng = AlertEngine([rule], m, send_fn=lambda a, r: outbox.append((a.id, len(outbox))))
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    m.values["cpu"] = 95.0
    for i in range(5):
        eng.tick(t0 + timedelta(seconds=60 * i))
    assert len(eng.firing_alerts()) == 1
    assert len(outbox) == 1

    m.values["cpu"] = 10.0
    for i in range(5, 11):
        eng.tick(t0 + timedelta(seconds=60 * i))
    assert eng.firing_alerts() == []
    assert len(outbox) == 2


def test_no_email_inside_maintenance_window():
    m = FakeMetrics()
    rule = AlertRule("r1", "High CPU", "threshold", "cpu", ">", 90.0, for_s=0, severity="critical", scope={"component": "jenkins/db"}, notify=["ops@corp"])
    outbox = []
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    win = MaintenanceWindow("w1", {"component": "jenkins/db"}, t0, t0 + timedelta(hours=1), "patching", "admin")
    eng = AlertEngine([rule], m, windows_fn=lambda _now: [win], send_fn=lambda a, r: outbox.append(a))
    m.values["cpu"] = 95.0
    eng.tick(t0 + timedelta(minutes=5))
    assert outbox == []
    assert eng.firing_alerts()[0].component_id == "jenkins/db"


def test_absence_rule_fires_when_no_data():
    m = FakeMetrics()
    rule = AlertRule("r1", "Missing", "absence", "up", ">", 0.0, for_s=120, severity="warning", scope={"component": "jenkins/db"}, notify=[])
    eng = AlertEngine([rule], m)
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    eng.tick(t0)
    eng.tick(t0 + timedelta(seconds=120))
    assert len(eng.firing_alerts()) == 1


def test_composite_fires_only_when_all_fire():
    m = FakeMetrics()
    r1 = AlertRule("r1", "R1", "threshold", "m1", ">", 10.0, for_s=0, severity="warning", scope={"component": "jenkins/db"}, notify=[])
    r2 = AlertRule("r2", "R2", "threshold", "m2", ">", 10.0, for_s=0, severity="warning", scope={"component": "jenkins/db"}, notify=[])
    rc = AlertRule("rc", "RC", "composite", "", ">", 0.0, for_s=0, severity="critical", scope={"component": "jenkins/db"}, notify=[], all_of=["r1", "r2"])
    eng = AlertEngine([r1, r2, rc], m)
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    m.values["m1"] = 20.0
    m.values["m2"] = 5.0
    eng.tick(t0)
    assert all(a.rule_id != "rc" for a in eng.firing_alerts())
    m.values["m2"] = 20.0
    eng.tick(t0 + timedelta(minutes=1))
    assert any(a.rule_id == "rc" for a in eng.firing_alerts())


def test_flapping_marked_and_single_email():
    m = FakeMetrics()
    rule = AlertRule("r1", "Flap", "threshold", "cpu", ">", 90.0, for_s=0, severity="warning", scope={"component": "jenkins/db"}, notify=["ops@corp"])
    outbox = []
    eng = AlertEngine([rule], m, resolving_s=60, send_fn=lambda a, _r: outbox.append(a.flapping))
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    t = t0
    for _ in range(4):
        m.values["cpu"] = 95.0
        eng.tick(t)
        t += timedelta(minutes=2)
        m.values["cpu"] = 10.0
        eng.tick(t)
        t += timedelta(minutes=2)
        eng.tick(t)
        t += timedelta(minutes=2)
    assert eng.firing_alerts()[0].flapping is True
    assert outbox.count(True) == 1


def test_viewer_cannot_create_rule(tmp_path):
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=FakeDir()))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    csrf = c.cookies.get("sentinel_csrf", "")
    r = c.post(
        "/api/alerts/rules",
        json={"name": "R", "kind": "threshold", "query": "up", "op": "<", "threshold": 1, "for_s": 60, "severity": "critical"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 403


class MultiSeriesMetrics:
    """A rule query that returns one series per node/controller/mirror (no top-level aggregation)."""

    def __init__(self, values: list[float]):
        self.values = values

    def instant(self, query: str) -> list[Sample]:
        now = datetime.now(timezone.utc)
        return [Sample({"node": f"n{i}"}, v, now) for i, v in enumerate(self.values)]


def test_any_series_breaching_fires_not_only_the_first():
    # Store order is not "worst first": node 0 is up, node 1 is down. Before the fix only
    # samples[0] was compared, so "jenkins_controller_up < 1" never fired with 10 controllers.
    m = MultiSeriesMetrics([1.0, 0.0, 1.0])
    rule = AlertRule("r-up", "Node down", "threshold", "node_up", "<", 1.0, for_s=0, severity="critical", scope={"app": "x"})
    eng = AlertEngine([rule], m, send_fn=lambda a, r: None)
    eng.tick(datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc))
    fired = eng.firing_alerts()
    assert len(fired) == 1 and fired[0].last_value == 0.0


def test_multi_series_value_is_the_worst_breach_and_all_ok_stays_quiet():
    m = MultiSeriesMetrics([100.0, 900.0, 400.0])
    rule = AlertRule("r-lag", "Lag", "threshold", "lag", ">", 300.0, for_s=0, severity="warning", scope={"app": "x"})
    eng = AlertEngine([rule], m, send_fn=lambda a, r: None)
    t0 = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
    eng.tick(t0)
    assert [a.last_value for a in eng.firing_alerts()] == [900.0]
    m.values = [1.0, 2.0]
    for i in range(1, 8):
        eng.tick(t0 + timedelta(seconds=60 * i))
    assert eng.firing_alerts() == []
