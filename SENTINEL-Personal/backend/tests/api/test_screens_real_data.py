from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from sentinel.alerts.engine import AlertRow
from sentinel.auth.session import SESSION_COOKIE, sign_session
from sentinel.correlate.engine import ProblemRow
from sentinel.db import get_session
from sentinel.inventory.models import AppFile, Component, TargetVersion
from sentinel.itsm.models import ChangeRow
from sentinel.main import create_app
from sentinel.packs.facts import PackFactRow
from sentinel.settings_store import SettingRow
from sentinel.stores.metrics import Sample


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


def test_screens_return_real_data_from_stores(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_DATABASE_URL", f"sqlite:///{tmp_path}/real.db")
    app = create_app()
    now = datetime.now(timezone.utc)

    # Seed inventory with jenkins + k8s + avi + nas + slo_objective
    app.state.inventory_store.current.apps["jenkins"] = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="ops",
        snow_ci="CI-JNK",
        slo_objective=99.95,
        target_versions=[TargetVersion(category="app", version="2.452.1")],
        components=[
            Component(id="jnk-url", kind="url", name="Jenkins UI", owner_group="ops", hosts=["https://jenkins.local"]),
            Component(id="k8s-1", kind="k8s_cluster", name="K8s Prod", owner_group="ops"),
            Component(id="avi-1", kind="avi_vs", name="Avi VIP", owner_group="ops"),
            Component(id="nas-1", kind="nas_share", name="NAS Builds", owner_group="ops"),
        ],
    )
    app.state.inventory_store.current.components["jnk-url"] = app.state.inventory_store.current.apps["jenkins"].components[0]
    app.state.inventory_store.current.components["k8s-1"] = app.state.inventory_store.current.apps["jenkins"].components[1]
    app.state.inventory_store.current.components["avi-1"] = app.state.inventory_store.current.apps["jenkins"].components[2]
    app.state.inventory_store.current.components["nas-1"] = app.state.inventory_store.current.apps["jenkins"].components[3]

    # Seed Metrics
    t0 = now - timedelta(days=5)
    t1 = now - timedelta(days=1)
    app.state.metrics = StubMetrics(
        instant_map={
            "cert_expiry_days": [Sample(name="cert_expiry_days", labels={"host": "jenkins.local", "sentinel_app": "jenkins"}, value=18.0, at=now)],
            "journey_up": [Sample(name="journey_up", labels={"sentinel_app": "jenkins", "journey": "login"}, value=1.0, at=now)],
            "kube_node_status_condition": [Sample(name="kube_node_status_condition", labels={"cluster": "k8s-1", "node": "n1", "condition": "Ready"}, value=1.0, at=now)],
            "kube_pod_status_phase": [Sample(name="kube_pod_status_phase", labels={"cluster": "k8s-1", "pod": "p1", "phase": "Failed"}, value=1.0, at=now)],
            "avi_vs_up": [Sample(name="avi_vs_up", labels={"component": "avi-1"}, value=1.0, at=now)],
            "nas_share_up": [Sample(name="nas_share_up", labels={"component": "nas-1"}, value=1.0, at=now)],
            "nas_used_pct": [Sample(name="nas_used_pct", labels={"component": "nas-1"}, value=72.0, at=now)],
            "sentinel_component_status": [Sample(name="sentinel_component_status", labels={"sentinel_app": "jenkins", "component": "jnk-url"}, value=1.0, at=now)],
            "url_up": [Sample(name="url_up", labels={"sentinel_app": "jenkins"}, value=1.0, at=now)],
        },
        range_map={
            "disk_used_pct": [
                Sample(name="disk_used_pct", labels={"host": "jnk-1", "mount": "/"}, value=60.0, at=t0),
                Sample(name="disk_used_pct", labels={"host": "jnk-1", "mount": "/"}, value=68.0, at=t1),
            ],
            "sentinel_component_status": [
                Sample(name="sentinel_component_status", labels={"sentinel_app": "jenkins"}, value=1.0, at=t0),
                Sample(name="sentinel_component_status", labels={"sentinel_app": "jenkins"}, value=1.0, at=t1),
            ],
        },
    )

    # Seed DB
    db = app.state.session_factory()
    try:
        db.add(
            PackFactRow(
                app="jenkins",
                kind="version",
                key="jenkins",
                value="2.440.0",
                detail_json="{}",
                updated_at=now,
            )
        )
        db.add(
            PackFactRow(
                app="bitbucket",
                kind="licence",
                key="bitbucket",
                value="45",
                detail_json='{"seats_used": 45, "seats_total": 100, "source": "api"}',
                updated_at=now,
            )
        )
        db.add(
            ChangeRow(
                number="CHG00999",
                ci="CI-JNK",
                short_description="Upgrade plugin",
                state="scheduled",
                planned_start=now - timedelta(hours=3),
                planned_end=now + timedelta(days=1),
            )
        )
        db.add(
            AlertRow(
                id="alert-1",
                rule_id="jnk-blocked",
                component_id="jenkins/jnk-url",
                severity="critical",
                started_at=now - timedelta(minutes=20),
                ended_at=None,
                last_value=15.0,
            )
        )
        db.add(
            AlertRow(
                id="alert-resolved",
                rule_id="jnk-blocked",
                component_id="jenkins/jnk-url",
                severity="warning",
                started_at=now - timedelta(hours=2),
                ended_at=now - timedelta(hours=1),
                last_value=12.0,
            )
        )
        db.add(
            ProblemRow(
                id="prob-1",
                status="open",
                root="jenkins/jnk-url",
                layer="edge",
                confidence=0.9,
                candidates=[],
                affected_components=["jenkins/jnk-url"],
                affected_apps=["app:jenkins"],
                at_risk_apps=[],
                started_at=now - timedelta(minutes=15),
                likely_change=None,
                alerts=["alert-1"],
                folded_alerts=1,
            )
        )
        db.add(SettingRow(section="report_schedules", data={"schedules": [{"id": "weekly-1", "kind": "weekly", "recipients": ["ops@example.com"]}]}))
        db.commit()
    finally:
        db.close()

    client = _auth_client(app)

    lic = client.get("/api/licences").json()
    assert len(lic["licences"]) == 1
    assert lic["licences"][0]["product"] == "bitbucket"
    assert len(lic["certificates"]) == 1
    assert lic["certificates"][0]["days_left"] == 18.0

    ver = client.get("/api/versions").json()
    assert ver["categories"]["app"][0]["version"] == "2.440.0"
    assert len(ver["drift"]) == 1
    assert ver["drift"][0]["expected"] == "2.452.1"

    cap = client.get("/api/capacity").json()
    assert len(cap["items"]) >= 1
    assert cap["items"][0]["host"] == "jnk-1"
    assert cap["items"][0]["hits_limit_at"] is not None

    hist = client.get("/api/history").json()
    assert len(hist["incidents"]) >= 1
    assert any(i["id"] == "prob-1" for i in hist["incidents"])

    inbox = client.get("/api/inbox").json()
    assert len(inbox["items"]) == 1
    assert inbox["items"][0]["id"] == "alert-1"

    jrn = client.get("/api/journeys/jenkins").json()
    assert len(jrn["runs"]) == 1

    k8s = client.get("/api/kubernetes").json()
    k8s_1 = next(c for c in k8s["clusters"] if c["id"] == "k8s-1")
    assert len(k8s_1["nodes"]) == 1
    assert len(k8s_1["unhealthy_pods"]) == 1

    avi_nas = client.get("/api/avi-nas").json()
    avi_1 = next(v for v in avi_nas["virtual_services"] if v["id"] == "avi-1")
    nas_1 = next(n for n in avi_nas["nas_shares"] if n["id"] == "nas-1")
    assert avi_1["up"] is True
    assert nas_1["used_pct"] == 72.0

    st = client.get("/api/status").json()
    assert len(st["current_problems"]) == 1
    assert st["current_problems"][0]["id"] == "prob-1"

    rep = client.get("/api/reports").json()
    assert len(rep["schedules"]) == 1
    assert rep["schedules"][0]["id"] == "weekly-1"

    mgmt = client.get("/api/management").json()
    jnk_m = next(a for a in mgmt["apps"] if a["app"] == "jenkins")
    assert jnk_m["incidents"] >= 1
    assert jnk_m["mttr_minutes"] == 60.0

    slos = client.get("/api/slos").json()
    jnk_s = next(s for s in slos["slos"] if s["app"] == "jenkins")
    assert jnk_s["objective"] == 99.95
    assert jnk_s["sli"] == 100.0
