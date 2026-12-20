"""17 Dec fresh-review items A2-A6, checked through the API in stg_demo and staging."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.demo.catalog import generate_all
from sentinel.demo.logs import DemoLogStore
from sentinel.demo.seed import seed_demo
from sentinel.envscope import filter_inventory
from sentinel.inventory.loader import InventoryStore
from sentinel.main import create_app

ROOT = Path(__file__).parents[3]
DEMO = {"X-Sentinel-Env": "stg_demo"}
STG = {"X-Sentinel-Env": "staging"}


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name="Admin", email="", groups=["sentinel-admins"])


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("fresh")
    settings = Settings(
        environment="staging",
        environments=["prod", "staging"],
        demo_env=True,
        inventory_dir=ROOT / "fixtures/inventory-example",
        demo_inventory_dir=ROOT / "fixtures/inventory-demo",
        database_url=f"sqlite:///{tmp / 'fresh.db'}",
        ui_dist_dir=tmp / "no-ui",
        api_metrics_push=False,
    )
    seed_demo(settings, reset=True)
    demo_inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory
    now = datetime.now(timezone.utc)
    samples = generate_all(demo_inv, now, now=now)

    class _Metrics:
        def instant(self, query, extra_filters=None):
            return [s for s in samples if s.name in query]

        def instant_by_name(self, names, extra_filters=None):
            out = {n: [] for n in names}
            for s in samples:
                if s.name in out:
                    out[s.name].append(s)
            return out

        def range(self, query, start, end, step, extra_filters=None):
            return []

    app = create_app(settings=settings, directory=_FakeDir(), metrics=_Metrics(),
                     log_store=DemoLogStore(ROOT / "fixtures/inventory-demo"))
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    return c


def test_a4_demo_does_not_show_real_env_all_shared_items(client):
    demo = client.get("/api/estate/graph", headers=DEMO).json()
    ids = {s["id"] for s in demo["shared"]}
    assert "shared/corp-ldap" not in ids and "shared/corp-sso" not in ids
    assert all(i.startswith("shared/demo-") for i in ids)
    stg = client.get("/api/estate/graph", headers=STG).json()
    assert "shared/corp-ldap" in {s["id"] for s in stg["shared"]}


def test_a4_filter_inventory_keeps_env_all_for_prod_and_staging_only():
    inv = InventoryStore(ROOT / "fixtures/inventory-example").reload().inventory
    assert "corp-ldap" in filter_inventory(inv, "prod", "prod").shared
    assert "corp-ldap" in filter_inventory(inv, "staging", "prod").shared
    assert "corp-ldap" not in filter_inventory(inv, "stg_demo", "prod").shared


def test_a2_shared_items_get_a_status_with_its_source(client):
    demo = client.get("/api/estate/graph", headers=DEMO).json()
    by_id = {s["id"]: s for s in demo["shared"]}
    # LDAP has its own check in demo
    assert by_id["shared/demo-corp-ldap"]["status"] == "healthy"
    assert by_id["shared/demo-corp-ldap"]["status_source"] == "check"
    # PostgreSQL, NAS, Avi, K8s come from the components that depend on them
    for sid in ("shared/demo-pg-core", "shared/demo-nas-emea", "shared/demo-avi-emea", "shared/demo-k8s-build"):
        assert by_id[sid]["status"] in ("healthy", "warning", "critical"), (sid, by_id[sid])
        assert by_id[sid]["status_source"] in ("derived", "problem")  # the demo seeds one problem rooted on a shared item
        assert by_id[sid]["status_reason"]
    # App map uses the same shared status
    m = client.get("/api/apps/demo-jenkins/map", headers=DEMO).json()
    node = next(n for n in m["nodes"] if n["id"] == "shared/demo-pg-core")
    assert node["status"] == by_id["shared/demo-pg-core"]["status"]


def test_a3_critical_app_lists_its_causes(client):
    body = client.get("/api/correlation/by-app/demo-jenkins", headers=DEMO).json()
    assert body["status"] in ("critical", "warning")
    assert body["causes"], body
    for c in body["causes"]:
        assert c["status"] in ("critical", "warning")
        assert c["id"] and c["kind"] in ("component", "host")
    # status is never better than its worst cause (demo-sonarqube: UI check critical)
    sq = client.get("/api/correlation/by-app/demo-sonarqube", headers=DEMO).json()
    assert any(c["status"] == "critical" for c in sq["causes"]), sq
    assert sq["status"] == "critical"
    healthy = client.get("/api/correlation/by-app/demo-bitbucket", headers=DEMO).json()
    assert all(c["status"] in ("critical", "warning") for c in healthy["causes"])


def test_a6_apps_carry_real_regions(client):
    demo = client.get("/api/estate/graph", headers=DEMO).json()
    by_app = {a["app"]: a for a in demo["apps"]}
    assert by_app["demo-jenkins"]["regions"] == ["apac", "emea"]
    assert by_app["demo-teamcity"]["regions"] == ["amer"]
    stg = client.get("/api/estate/graph", headers=STG).json()
    assert all(set(a["regions"]) <= {"emea", "apac", "amer"} for a in stg["apps"])
