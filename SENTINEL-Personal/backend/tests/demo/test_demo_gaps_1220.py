"""20 Dec demo gaps (Praveen): every demo app on Certificates & licences, sample anomalies,
and the worker's anomaly jobs leave the demo rows alone."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.db import make_engine, make_session_factory
from sentinel.demo.catalog import generate_all
from sentinel.demo.logs import DemoLogStore
from sentinel.demo.seed import purge_demo, seed_demo
from sentinel.inventory.loader import InventoryStore
from sentinel.jobs import predict_jobs
from sentinel.main import create_app
from sentinel.predict.store import AnomalyRow

ROOT = Path(__file__).parents[3]
DEMO = {"X-Sentinel-Env": "stg_demo"}
STG = {"X-Sentinel-Env": "staging"}
PRODUCT_APPS = {"demo-artifactory", "demo-bitbucket", "demo-fortify", "demo-github", "demo-jenkins",
                "demo-nexusiq", "demo-sonarqube", "demo-teamcity"}


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name="Admin", email="", groups=["sentinel-admins"])


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("gaps")
    settings = Settings(
        environment="staging", environments=["prod", "staging"], demo_env=True,
        inventory_dir=ROOT / "fixtures/inventory-example", demo_inventory_dir=ROOT / "fixtures/inventory-demo",
        database_url=f"sqlite:///{tmp / 'gaps.db'}", ui_dist_dir=tmp / "no-ui", api_metrics_push=False,
    )
    counts = seed_demo(settings, reset=True)
    demo_inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory
    now = datetime.now(timezone.utc)
    samples = generate_all(demo_inv, now, now=now)

    class _Metrics:
        def instant(self, query, extra_filters=None):
            return [s for s in samples if s.name == query]

        def instant_by_name(self, names, extra_filters=None):
            return {n: [s for s in samples if s.name == n] for n in names}

        def range(self, query, start, end, step, extra_filters=None):
            return []

    app = create_app(settings=settings, directory=_FakeDir(), metrics=_Metrics(),
                     log_store=DemoLogStore(ROOT / "fixtures/inventory-demo"))
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    return c, settings, counts


def test_every_demo_product_app_has_a_licence_and_a_url_certificate(env):
    c, _, _ = env
    body = c.get("/api/licences", headers=DEMO).json()
    assert {r["app"] for r in body["licences"]} >= PRODUCT_APPS
    url_certs = [r for r in body["certificates"] if any(l.startswith("https://") for l in r["locations"])]
    assert {r["app"] for r in url_certs} >= PRODUCT_APPS
    assert any(r["days_left"] < 14 for r in url_certs) and any(r["days_left"] > 90 for r in url_certs)
    assert all(r["fingerprint"] for r in url_certs)
    # Never leaks into the real environment
    assert not any(r["app"].startswith("demo-") for r in c.get("/api/licences", headers=STG).json()["licences"])


def test_demo_anomalies_cover_every_family_open_and_closed(env):
    c, _, counts = env
    assert counts["anomalies"] == 8
    open_rows = c.get("/api/anomalies", headers=DEMO).json()["anomalies"]
    all_rows = c.get("/api/anomalies?status=all", headers=DEMO).json()["anomalies"]
    assert {r["family"] for r in open_rows} == {"slowness", "resource", "logs", "errors"}
    assert len(all_rows) == 8 and len(open_rows) == 6
    assert {r["confidence"] for r in open_rows} == {"low", "medium", "high"}
    assert c.get("/api/anomalies", headers=STG).json()["anomalies"] == []
    ex = c.get("/api/anomalies/demo-anom-1/explain", headers=DEMO)
    assert ex.status_code == 200 and ex.json()["anomaly"]["id"] == "demo-anom-1"


def test_worker_anomaly_jobs_never_close_or_alert_demo_rows(env):
    _, settings, _ = env
    sf = make_session_factory(make_engine(settings.database_url))
    now = datetime.now(timezone.utc) + timedelta(hours=2)
    with sf() as s:
        predict_jobs._close_stale(s, set(), ("spike", "cold_start", "creep", "shift", "silence"), now)
        s.commit()
        assert all(r.ended is None for r in s.scalars(select(AnomalyRow).where(AnomalyRow.id.in_(
            ["demo-anom-1", "demo-anom-2", "demo-anom-3", "demo-anom-4", "demo-anom-5", "demo-anom-6"]))))

        class _Engine:
            items = None

            def sync_detected(self, kind, items, at):
                _Engine.items = items

        demo_inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory

        class _Store:
            current = demo_inv

        class _Ctx:
            state = {"alert_engine": _Engine()}
            now = datetime.now(timezone.utc)
            inventory_store = _Store()

        predict_jobs._sync_anomaly_alerts(_Ctx(), s, demo_inv, predict_jobs.AnomalyConfig())
        assert _Engine.items == []


def test_purge_removes_demo_anomalies(env):
    _, settings, _ = env
    deleted = purge_demo(settings)
    assert deleted["anomalies"] == 8
    seed_demo(settings, reset=True)  # leave the module's data as it was


def test_bootstrap_maintenance_banner_stays_in_its_env(env):
    """A demo maintenance window must not show as an active banner in STG (found in 20 Dec UI walk)."""
    c, _settings, _counts = env
    stg = c.get("/api/bootstrap", headers=STG).json()["active_maintenance"]
    demo = c.get("/api/bootstrap", headers=DEMO).json()["active_maintenance"]
    assert not any(w["id"].startswith("demo-") for w in stg)
    assert "demo-mw-active" in {w["id"] for w in demo}
