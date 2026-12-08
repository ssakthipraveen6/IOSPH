from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.demo.catalog import generate_all
from sentinel.demo.logs import DemoLogStore
from sentinel.demo.seed import seed_demo
from sentinel.inventory.loader import InventoryStore
from sentinel.main import create_app
from sentinel.stores.metrics import Sample, Series

ROOT = Path(__file__).parents[3]


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name="Demo Admin", email="", groups=["sentinel-admins"])


def test_every_view_has_data_in_stg_demo(tmp_path):
    db_path = tmp_path / "demo_views.db"
    settings = Settings(
        environment="staging",
        environments=["prod", "staging"],
        demo_env=True,
        inventory_dir=ROOT / "fixtures/inventory-example",
        demo_inventory_dir=ROOT / "fixtures/inventory-demo",
        excel_dashboards_dir=ROOT / "fixtures/excel-dashboards-example",
        database_url=f"sqlite:///{db_path}",
        ui_dist_dir=tmp_path / "no-ui",
        api_metrics_push=False,
    )
    seed_demo(settings, reset=True)

    demo_inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory
    now = datetime.now(timezone.utc)
    samples_now = generate_all(demo_inv, now, now=now)
    samples_prev = generate_all(demo_inv, now - timedelta(days=3), now=now)

    class _DemoMetrics:
        def instant(self, query: str, extra_filters=None):
            if "avg_over_time" in query:
                return [s for s in samples_now if s.name == "sentinel_component_status"]
            return [s for s in samples_now if s.name in query or "__name__" in query]

        def instant_by_name(self, names, extra_filters=None):
            out = {n: [] for n in names}
            for s in samples_now:
                if s.name in out:
                    out[s.name].append(s)
            return out

        def range(self, query: str, start, end, step, extra_filters=None):
            by_key: dict[tuple[str, tuple[tuple[str, str], ...]], list[tuple[datetime, float]]] = {}
            labels_map: dict[tuple[str, tuple[tuple[str, str], ...]], dict[str, str]] = {}
            for s in (*samples_prev, *samples_now):
                if s.name in query:
                    k = (s.name, tuple(sorted(s.labels.items())))
                    by_key.setdefault(k, []).append((s.at, s.value))
                    labels_map[k] = s.labels
            return [Series(labels=labels_map[k], points=pts) for k, pts in by_key.items()]

    app = create_app(
        settings=settings,
        directory=_FakeDir(),
        metrics=_DemoMetrics(),
        log_store=DemoLogStore(ROOT / "fixtures/inventory-demo"),
    )
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    hdr = {"X-Sentinel-Env": "stg_demo"}

    list_checks = [
        ("/api/health", "apps"),
        ("/api/estate", "apps"),
        ("/api/topology", "apps"),
        ("/api/apps", "apps"),
        ("/api/hosts", "hosts"),
        ("/api/databases", "databases"),
        ("/api/kubernetes", "clusters"),
        ("/api/avi-nas", "virtual_services"),
        ("/api/checks", "checks"),
        ("/api/platform", "jobs"),
        ("/api/fleet", "hosts"),
        ("/api/capacity", "items"),
        ("/api/problems", "problems"),
        ("/api/inbox", "items"),
        ("/api/approvals", "requests"),
        ("/api/changes", "timeline"),
        ("/api/maintenance", "windows"),
        ("/api/security", "findings"),
        ("/api/versions", "categories"),
        ("/api/versions", "hosts"),
        ("/api/versions", "charts"),
        ("/api/issues", "items"),
        ("/api/journeys/demo-jenkins", "runs"),
        ("/api/dynatrace/problems", "items"),
        ("/api/licences", "certificates"),
        ("/api/management", "apps"),
        ("/api/slos", "slos"),
        ("/api/dashboards", "dashboards"),
        ("/api/alerts/rules", "rules"),
        ("/api/reports", "schedules"),
        ("/api/audit", "events"),
        ("/api/excel-dashboards", "apps"),
        ("/api/logs", "lines"),
    ]
    for path, key in list_checks:
        r = c.get(path, headers=hdr)
        assert r.status_code == 200, f"{path} returned {r.status_code}"
        body = r.json()
        assert body.get("degraded") is not True, f"{path} was degraded"
        assert len(body.get(key, [])) > 0, f"{path} had empty '{key}'"
