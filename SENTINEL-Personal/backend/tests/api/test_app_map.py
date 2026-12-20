from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sentinel.inventory.depmap import Link
from sentinel.inventory.links import record_links
from sentinel.stores.metrics import StoreUnavailable
from tests.api.test_env_toggle import PROD, _app
from tests.api.test_validation2_fixes import _auth_client


def test_app_map_and_estate_graph_endpoints(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    anon = TestClient(app)
    assert anon.get("/api/apps/jenkins/map").status_code == 401
    assert anon.get("/api/estate/graph").status_code == 401

    client = _auth_client(app)
    assert client.get("/api/apps/no-such-app/map", headers=PROD).status_code == 404

    r = client.get("/api/apps/jenkins/map?at=now", headers=PROD)
    assert r.status_code == 200
    body = r.json()
    assert body["app"] == "jenkins"
    assert len(body["nodes"]) > 0
    assert len(body["links"]) > 0

    g = client.get("/api/estate/graph", headers=PROD)
    assert g.status_code == 200
    gbody = g.json()
    assert any(a["app"] == "jenkins" for a in gbody["apps"])
    assert len(gbody["shared"]) > 0


def test_b1_discovered_links_and_stale(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    with app.state.session_factory() as s:
        record_links(
            s,
            [
                Link(src="app:jenkins", dst="shared/nas-emea", kind="discovered_mount", source="probe", confidence=0.9),
                Link(src="app:bitbucket", dst="shared/pg-core", kind="discovered_db", source="probe", confidence=0.9),
            ],
            now - timedelta(days=30),
        )
        s.commit()

    client = _auth_client(app)
    body = client.get("/api/apps/jenkins/map?at=now", headers=PROD).json()
    disc = [lk for lk in body["links"] if lk["source"] != "yaml" and lk["kind"] == "discovered_mount"]
    assert len(disc) == 1
    assert disc[0]["stale"] is True
    # T1.4: bitbucket's discovered link does not appear on jenkins's map
    assert not any(lk["kind"] == "discovered_db" for lk in body["links"])


def test_b2_metrics_unavailable_returns_200_degraded(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)

    class DownMetrics:
        def instant(self, *args, **kwargs):
            raise StoreUnavailable("vm down")
        def range(self, *args, **kwargs):
            raise StoreUnavailable("vm down")

    orig_metrics = app.state.metrics
    app.state.metrics = DownMetrics()
    client = _auth_client(app)

    r1 = client.get("/api/apps/jenkins/map?at=now", headers=PROD)
    assert r1.status_code == 200
    assert r1.json()["degraded"] is True
    assert all(n["status"] == "no_data" for n in r1.json()["nodes"])

    r2 = client.get("/api/estate/graph", headers=PROD)
    assert r2.status_code == 200
    assert r2.json()["degraded"] is True

    # T2.3: after recovery, next call returns degraded=False
    app.state.metrics = orig_metrics
    r3 = client.get("/api/estate/graph", headers=PROD)
    assert r3.status_code == 200
    assert not r3.json().get("degraded", False)


def test_b8_stg_demo_estate_graph_matches_correlation(tmp_path, monkeypatch):
    from pathlib import Path
    from sentinel.config import Settings
    from sentinel.main import create_app

    root = Path(__file__).parents[3]
    monkeypatch.setenv("SENTINEL_DATABASE_URL", f"sqlite:///{tmp_path / 'demo.db'}")
    monkeypatch.setenv("SENTINEL_DEMO_ENV", "true")
    monkeypatch.setenv("SENTINEL_ENVIRONMENT", "staging")
    monkeypatch.setenv("SENTINEL_DIRECTORY", "fake")
    monkeypatch.setenv("SENTINEL_SECRET_PROVIDER", "env")
    monkeypatch.setenv("SENTINEL_INVENTORY_DIR", str(root / "fixtures" / "inventory-example"))
    monkeypatch.setenv("SENTINEL_DEMO_INVENTORY_DIR", str(root / "fixtures" / "inventory-demo"))
    app = create_app(Settings())
    client = _auth_client(app)
    hdr = {"X-Sentinel-Env": "stg_demo"}
    g = client.get("/api/estate/graph", headers=hdr)
    assert g.status_code == 200
    apps = g.json()["apps"]
    assert any(a["status"] != "no_data" for a in apps)
    demo_jnk = next(a for a in apps if a["app"] == "demo-jenkins")
    corr = client.get("/api/correlation/by-app/demo-jenkins", headers=hdr).json()
    assert demo_jnk["status"] == corr["status"]


def test_b3_time_slider_and_b5_overlays(tmp_path, monkeypatch):
    from sentinel.alerts.engine import AlertRow
    from sentinel.correlate.engine import ProblemRow
    from sentinel.itsm.models import ChangeRow
    from sentinel.maintenance import MaintenanceWindowRow
    from sentinel.stores.metrics import Sample

    app = _app(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)

    class TimeMetrics:
        def instant(self, query, extra_filters=None, time=None):
            if "sentinel_component_status" not in query:
                return []
            if time is not None and time < (now - timedelta(hours=3)).timestamp():
                return [Sample(labels={"sentinel_component": "jenkins/url"}, value=2.0, at=now)]
            return [Sample(labels={"sentinel_component": "jenkins/url"}, value=0.0, at=now)]

    app.state.metrics = TimeMetrics()

    with app.state.session_factory() as s:
        # T3.2 & T3.3: problem opened 2h ago and closed 30m ago (via alert ended_at)
        s.add(
            AlertRow(
                id="al-closed",
                rule_id="r1",
                component_id="jenkins/url",
                started_at=now - timedelta(hours=2),
                ended_at=now - timedelta(minutes=30),
                severity="critical",
                last_value=1.0,
            )
        )
        s.add(
            ProblemRow(
                id="p-2h",
                status="closed",
                root="jenkins/url",
                layer="edge",
                confidence=0.9,
                started_at=now - timedelta(hours=2),
                affected_apps=["jenkins"],
                alerts=["al-closed"],
                folded_alerts=1,
            )
        )
        # B5 (T5.1): change on component CI in last 24h; older change > 24h ignored
        inv_jnk = app.state.inventory_store.current.apps["jenkins"]
        comp_ci = next((c.snow_ci for c in inv_jnk.components if c.snow_ci), "CI-JNK-URL")
        s.add(ChangeRow(number="CHG001", ci=comp_ci, short_description="recent", state="implement", actual_start=now - timedelta(hours=2)))
        s.add(ChangeRow(number="CHG002", ci=inv_jnk.snow_ci, short_description="old", state="closed", actual_start=now - timedelta(hours=40)))
        # B5 (T5.4): active maintenance window on jenkins
        s.add(
            MaintenanceWindowRow(
                id="mw-1",
                scope={"app": "jenkins"},
                start=now - timedelta(minutes=10),
                end=now + timedelta(minutes=50),
                reason="patching",
                created_by="admin",
            )
        )
        s.commit()

    client = _auth_client(app)
    # T3.4: unknown at -> 422
    assert client.get("/api/apps/jenkins/map?at=99h", headers=PROD).status_code == 422

    # T3.1: at=6h gives critical; at=now gives healthy
    r6 = client.get("/api/apps/jenkins/map?at=6h", headers=PROD).json()
    assert "as_of" in r6
    url_6 = next(n for n in r6["nodes"] if n["id"] == "jenkins/url")
    assert url_6["status"] == "critical"

    rnow = client.get("/api/apps/jenkins/map?at=now", headers=PROD).json()
    url_now = next(n for n in rnow["nodes"] if n["id"] == "jenkins/url")
    assert url_now["status"] == "healthy"
    assert url_now["maintenance"] is True
    assert url_now.get("problem") is None  # closed 30m ago

    # T3.3: at=1h still sees problem closed 30m ago
    r1 = client.get("/api/apps/jenkins/map?at=1h", headers=PROD).json()
    url_1 = next(n for n in r1["nodes"] if n["id"] == "jenkins/url")
    assert url_1["problem"] is not None

    # T5.3: 40h old change does not mark app:jenkins
    app_node = next(n for n in rnow["nodes"] if n["id"] == "app:jenkins")
    assert app_node.get("changed_24h", False) is False
