from datetime import datetime, timezone
from pathlib import Path
import httpx
from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.demo.catalog import generate_all
from sentinel.envscope import allowed_environments, env_from_request
from sentinel.inventory.loader import InventoryStore
from sentinel.main import check_startup, create_app
from sentinel.stores.metrics import MetricsClient

ROOT = Path(__file__).parents[3]


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-admins"])


def test_demo_env_settings_and_prod_refusal():
    s_off = Settings(environment="staging", environments=["prod", "staging", "stg_demo"], demo_env=False, _env_file=None)
    assert "stg_demo" not in allowed_environments(s_off)
    assert env_from_request("stg_demo", s_off) == "staging"

    s_on = Settings(environment="staging", environments=["prod", "staging"], demo_env=True, _env_file=None)
    assert allowed_environments(s_on) == ["prod", "staging", "stg_demo"]
    assert env_from_request("stg_demo", s_on) == "stg_demo"

    s_prod = Settings(environment="prod", demo_env=True, _env_file=None)
    assert any("demo_env must be false in prod" in p for p in check_startup(s_prod))


def test_worker_metrics_client_excludes_stg_demo():
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.content.decode("utf-8"))
        return httpx.Response(200, json={"status": "success", "data": {"result": []}})

    mc = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)), exclude_env="stg_demo")
    mc.instant("up")
    assert len(seen) == 1
    assert "stg_demo" in seen[0]


def test_prod_and_stg_isolate_demo_data(tmp_path):
    demo_dir = ROOT / "fixtures/inventory-demo"
    demo_inv = InventoryStore(demo_dir, default_env="stg_demo").reload().inventory
    now = datetime.now(timezone.utc)
    demo_samples = generate_all(demo_inv, now)

    class _EnvAwareMetrics:
        def instant(self, query: str, extra_filters=None):
            filt = " ".join(extra_filters or [])
            want_demo = 'sentinel_env="stg_demo"' in filt
            if want_demo:
                return [s for s in demo_samples if s.name in query or "__name__" in query]
            return []

        def instant_by_name(self, names, extra_filters=None):
            filt = " ".join(extra_filters or [])
            want_demo = 'sentinel_env="stg_demo"' in filt
            if not want_demo:
                return {n: [] for n in names}
            out = {n: [] for n in names}
            for s in demo_samples:
                if s.name in out:
                    out[s.name].append(s)
            return out

        def range(self, query: str, start, end, step, extra_filters=None):
            return []

    settings = Settings(
        environment="staging",
        environments=["prod", "staging"],
        demo_env=True,
        inventory_dir=ROOT / "fixtures/inventory-example",
        demo_inventory_dir=demo_dir,
        database_url=f"sqlite:///{tmp_path / 'iso.db'}",
        ui_dist_dir=tmp_path / "no-ui",
        api_metrics_push=False,
    )
    app = create_app(settings=settings, directory=_FakeDir(), metrics=_EnvAwareMetrics())
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})

    for env in ("prod", "staging"):
        for path in ("/api/estate", "/api/apps", "/api/hosts", "/api/databases", "/api/checks", "/api/avi-nas", "/api/kubernetes"):
            text = c.get(path, headers={"X-Sentinel-Env": env}).text
            assert "demo-" not in text, f"{path} leaked demo- into {env}"
            assert "198.51.100." not in text, f"{path} leaked demo IP into {env}"

    demo_apps = c.get("/api/apps", headers={"X-Sentinel-Env": "stg_demo"}).json()["apps"]
    assert len(demo_apps) == 10
    assert all(a["app"].startswith("demo-") for a in demo_apps)


def test_unscoped_endpoints_hide_demo_in_prod_and_staging(tmp_path):
    from sentinel.demo.seed import seed_demo

    settings = Settings(
        environment="staging",
        environments=["prod", "staging"],
        demo_env=True,
        inventory_dir=ROOT / "fixtures/inventory-example",
        demo_inventory_dir=ROOT / "fixtures/inventory-demo",
        database_url=f"sqlite:///{tmp_path / 'iso_unscoped.db'}",
        ui_dist_dir=tmp_path / "no-ui",
        api_metrics_push=False,
    )
    seed_demo(settings, reset=True)
    app = create_app(settings=settings, directory=_FakeDir())
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})

    for env in ("prod", "staging"):
        for path in ("/api/dashboards", "/api/alerts/rules", "/api/reports", "/api/audit", "/api/inbox"):
            text = c.get(path, headers={"X-Sentinel-Env": env}).text
            assert "demo-" not in text, f"{path} leaked demo- into {env}"
            assert "demo-seed" not in text, f"{path} leaked demo-seed into {env}"

    for path, key in (
        ("/api/dashboards", "dashboards"),
        ("/api/alerts/rules", "rules"),
        ("/api/reports", "schedules"),
        ("/api/audit", "events"),
        ("/api/inbox", "items"),
    ):
        data = c.get(path, headers={"X-Sentinel-Env": "stg_demo"}).json()
        assert len(data.get(key, [])) > 0, f"{path} had no {key} in stg_demo"
