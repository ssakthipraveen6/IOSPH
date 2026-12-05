"""Fixes from the 30 Nov 2026 UI validation (after plan-10)."""
from datetime import datetime, timezone

from sentinel.inventory.models import AppFile, Component
from sentinel.inventory.shared import SharedItem
from sentinel.main import create_app
from sentinel.stores.metrics import Sample

from fastapi.testclient import TestClient

from sentinel.auth.session import SESSION_COOKIE, sign_session


class StubMetrics:
    def __init__(self, instant_map=None, range_map=None):
        self.instant_map = instant_map or {}
        self.range_map = range_map or {}
        self.written = []

    def write(self, samples):
        self.written.extend(samples)

    def instant(self, promql: str) -> list[Sample]:
        for key, vals in self.instant_map.items():
            if key in promql:
                return vals
        return []

    def range(self, promql: str, start: datetime, end: datetime, step_seconds: int = 3600) -> list[Sample]:
        for key, vals in self.range_map.items():
            if key in promql:
                return vals
        return []


def _auth_client(app):
    client = TestClient(app)
    cookie = sign_session(
        {
            "username": "admin@example.com",
            "display_name": "Admin",
            "role": "admin",
            "groups": ["sentinel-admins"],
            "checked_at": datetime.now(timezone.utc).isoformat(),
        },
        app.state.settings.session_secret,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    return client


class NamesMetrics(StubMetrics):
    def metric_names(self):
        return ["pack_up", "url_up", "url_response_ms"]


def _app(tmp_path, monkeypatch, metrics):
    monkeypatch.setenv("SENTINEL_DATABASE_URL", f"sqlite:///{tmp_path}/v2.db")
    app = create_app()
    app.state.metrics = metrics
    return app


def test_shared_k8s_clusters_are_listed(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, StubMetrics())
    app.state.inventory_store.current.shared["ci-build"] = SharedItem(
        id="ci-build", kind="k8s_cluster", name="CI Build Kubernetes Cluster", owner_group="platform", snow_ci="CI-K8S"
    )
    clusters = _auth_client(app).get("/api/kubernetes").json()["clusters"]
    shared_ids = [c["id"] for c in clusters if c.get("shared")]
    assert "ci-build" in shared_ids
    assert len(shared_ids) == len(set(shared_ids))


def test_metric_names_come_from_the_store(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, NamesMetrics())
    client = _auth_client(app)
    assert client.get("/api/metrics/names").json()["names"] == ["pack_up", "url_up", "url_response_ms"]
    assert client.get("/api/metrics/names?prefix=url_").json()["names"] == ["url_up", "url_response_ms"]


def test_management_availability_counts_critical_as_down(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    status = [Sample(name="sentinel_component_status", labels={"sentinel_app": "jenkins"}, value=2.0, at=now)]
    app = _app(tmp_path, monkeypatch, StubMetrics(range_map={"sentinel_component_status": status}))
    app.state.inventory_store.current.apps["jenkins"] = AppFile(
        app="jenkins", name="Jenkins", owner_group="ops", snow_ci="CI-JNK", components=[]
    )
    mgmt = _auth_client(app).get("/api/management").json()
    jnk = next(a for a in mgmt["apps"] if a["app"] == "jenkins")
    assert jnk["availability_pct"] == 0.0


def test_collectors_list_only_servers(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, StubMetrics())
    app.state.inventory_store.current.apps["jenkins"] = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="ops",
        snow_ci="CI-JNK",
        components=[
            Component(id="url", kind="url", name="UI", owner_group="ops", hosts=["https://jenkins.local"]),
            Component(id="ctl", kind="server", name="Controller", owner_group="ops", hosts=["jnk-ctl-01"]),
        ],
    )
    hosts = [r["host"] for r in _auth_client(app).get("/api/collectors").json()["collectors"]]
    assert hosts == ["jnk-ctl-01"]


def test_management_counts_app_wide_alerts(tmp_path, monkeypatch):
    from sentinel.alerts.engine import AlertRow

    app = _app(tmp_path, monkeypatch, StubMetrics())
    app.state.inventory_store.current.apps["jenkins"] = AppFile(
        app="jenkins", name="Jenkins", owner_group="ops", snow_ci="CI-JNK", components=[]
    )
    session = app.state.session_factory()
    session.add(AlertRow(id="a1", rule_id="jenkins_api_down", component_id="jenkins", severity="critical",
                         started_at=datetime.now(timezone.utc)))
    session.commit()
    mgmt = _auth_client(app).get("/api/management").json()
    assert next(a for a in mgmt["apps"] if a["app"] == "jenkins")["incidents"] == 1


def test_slo_counts_critical_as_down_and_healthy_as_up(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    status = [
        Sample(name="sentinel_component_status", labels={"sentinel_app": "jenkins"}, value=0.0, at=now),
        Sample(name="sentinel_component_status", labels={"sentinel_app": "nexus"}, value=2.0, at=now),
    ]
    app = _app(tmp_path, monkeypatch, StubMetrics(range_map={"sentinel_component_status": status}))
    for app_id in ("jenkins", "nexus"):
        app.state.inventory_store.current.apps[app_id] = AppFile(
            app=app_id, name=app_id, owner_group="ops", snow_ci="CI-X", components=[]
        )
    slos = {s["app"]: s for s in _auth_client(app).get("/api/slos").json()["slos"]}
    assert slos["jenkins"]["sli"] == 100.0
    assert slos["nexus"]["sli"] == 0.0
    assert slos["nexus"]["state"] == "critical"
    assert slos["jenkins"]["state"] == "ok"


def test_second_fix_request_returns_the_open_one(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch, StubMetrics())
    key, comp = next(
        ((k, c) for k, c in app.state.inventory_store.current.components.items() if c.fix_actions), (None, None)
    )
    assert comp is not None, "example inventory should have a component with a fix action"
    client = _auth_client(app)
    client.cookies.set("sentinel_csrf", "t")
    client.headers["X-CSRF-Token"] = "t"
    body = {"component_id": key, "action_id": comp.fix_actions[0]}
    first = client.post("/api/actions/request", json=body).json()
    assert "id" in first, first
    second = client.post("/api/actions/request", json=body).json()
    assert second["id"] == first["id"]
    assert second.get("duplicate") is True


def test_management_availability_counts_maintenance_as_up(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    status = [Sample(name="sentinel_component_status", labels={"sentinel_app": "jenkins"}, value=3.0, at=now)]
    app = _app(tmp_path, monkeypatch, StubMetrics(range_map={"sentinel_component_status": status}))
    app.state.inventory_store.current.apps["jenkins"] = AppFile(
        app="jenkins", name="Jenkins", owner_group="ops", snow_ci="CI-JNK", components=[]
    )
    mgmt = _auth_client(app).get("/api/management").json()
    jnk = next(a for a in mgmt["apps"] if a["app"] == "jenkins")
    assert jnk["availability_pct"] == 100.0


def test_slo_counts_maintenance_as_up(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    status = [Sample(name="sentinel_component_status", labels={"sentinel_app": "jenkins"}, value=3.0, at=now)]
    app = _app(tmp_path, monkeypatch, StubMetrics(range_map={"sentinel_component_status": status}))
    app.state.inventory_store.current.apps["jenkins"] = AppFile(
        app="jenkins", name="Jenkins", owner_group="ops", snow_ci="CI-JNK", components=[]
    )
    slos = {s["app"]: s for s in _auth_client(app).get("/api/slos").json()["slos"]}
    assert slos["jenkins"]["sli"] == 100.0
    assert slos["jenkins"]["state"] == "ok"
