from datetime import datetime, timezone
from pathlib import Path
from fastapi.testclient import TestClient

from sentinel.auth.ldap import Directory, DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.stores.metrics import Sample, Series


class _FakeDir(Directory):
    def authenticate(self, username: str, password: str) -> DirectoryUser | None:
        return DirectoryUser(username=username, display_name=username, email=f"{username}@example.com", groups=["sentinel-viewers"])


def test_infra_overview_returns_os_and_subsystem_summaries(tmp_path):
    class _FakeMetrics:
        def instant_by_name(self, names, extra_filters=None):
            now = datetime.now(timezone.utc)
            return {
                "up": [
                    Sample(name="up", labels={"host": "lin-01", "os": "linux"}, value=1.0, at=now),
                    Sample(name="up", labels={"host": "win-01", "os": "windows"}, value=1.0, at=now),
                ],
                "cpu_used_pct": [Sample(name="cpu_used_pct", labels={"host": "lin-01"}, value=42.5, at=now)],
                "mem_used_pct": [Sample(name="mem_used_pct", labels={"host": "lin-01"}, value=61.0, at=now)],
                "disk_used_pct": [Sample(name="disk_used_pct", labels={"host": "lin-01"}, value=55.0, at=now)],
                "postgresql_backends": [],
                "postgresql_cache_hit_ratio": [],
                "kube_pod_status_phase": [
                    Sample(name="kube_pod_status_phase", labels={"phase": "Running"}, value=1.0, at=now)
                ],
                "avi_vs_up": [Sample(name="avi_vs_up", labels={"vs": "vip-1"}, value=1.0, at=now)],
                "avi_vs_response_ms": [Sample(name="avi_vs_response_ms", labels={"vs": "vip-1"}, value=12.4, at=now)],
                "nas_share_up": [Sample(name="nas_share_up", labels={"share": "nas-1"}, value=1.0, at=now)],
                "nas_used_pct": [Sample(name="nas_used_pct", labels={"share": "nas-1"}, value=70.0, at=now)],
            }

        def instant(self, query, extra_filters=None):
            # Host rows come from the Hosts page queries: answer `up`, leave CPU/mem/disk empty.
            return self.instant_by_name(["up"])["up"] if query.endswith("(up)") else []

        def range(self, query, start, end, step_seconds, extra_filters=None):
            now = datetime.now(timezone.utc)
            return [Series(labels={"host": "lin-01"}, points=[(now, 42.5)])]

    inv_dir = Path(__file__).resolve().parents[3] / "fixtures/inventory-example"

    settings = Settings(
        environment="staging",
        environments=["staging"],
        # The example inventory has no env: lines; count it as this staging install's own.
        inventory_default_env="staging",
        demo_env=False,
        inventory_dir=inv_dir,
        database_url=f"sqlite:///{tmp_path / 'infra.db'}",
        ui_dist_dir=tmp_path / "no-ui",
        api_metrics_push=False,
    )
    app = create_app(settings=settings, directory=_FakeDir(), metrics=_FakeMetrics())
    client = TestClient(app)
    client.post("/api/auth/login", json={"username": "admin", "password": "pw"})

    r = client.get("/api/infra/overview")
    assert r.status_code == 200
    body = r.json()
    assert body["linux"]["total"] >= 1
    assert body["windows"]["total"] >= 1
    assert body["kubernetes"]["pods_running"] == 1
    assert body["avi_vips"]["up"] == 1
    assert body["nas"]["up"] == 1
    assert len(body["timeseries"]["cpu"]) >= 1  # average + busiest host

    cat = client.get("/api/infra/catalog")
    assert cat.status_code == 200
    cat_body = cat.json()
    assert cat_body["total_apps"] >= 1
    first_app = next(a for a in cat_body["apps"] if a["components"])
    first_comp = first_app["components"][0]["short_id"]

    comp = client.get(f"/api/apps/{first_app['app']}/components/{first_comp}")
    assert comp.status_code == 200
    assert comp.json()["component"]["short_id"] == first_comp

    co = client.get("/api/infra/console-overview")
    assert co.status_code == 200
    assert len(co.json()["kpis"]) == 4
    assert co.json()["chain_name"] is None  # no golden-path.yaml: built-in delivery chain

    geo = client.get(f"/api/infra/geo/{first_app['app']}")
    assert geo.status_code == 200
    assert len(geo.json()["regions"]) >= 1


def test_app_id_for_pack_finds_app_by_pack_not_by_id():
    from types import SimpleNamespace
    from sentinel.api.infra import app_id_for_pack

    inv = SimpleNamespace(apps={
        "ci-prod": SimpleNamespace(pack="jenkins"),
        "jenkins": SimpleNamespace(pack=None),  # no pack: its id stands in
        "repo": SimpleNamespace(pack="bitbucket"),
    })
    assert app_id_for_pack(inv, "jenkins") == "ci-prod"
    assert app_id_for_pack(inv, "bitbucket") == "repo"
    assert app_id_for_pack(inv, "artifactory") is None
