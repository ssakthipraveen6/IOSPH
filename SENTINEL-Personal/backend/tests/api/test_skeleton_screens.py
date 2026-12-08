from datetime import datetime, timezone
from pathlib import Path
from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.stores.logs import LogLine
from sentinel.stores.metrics import Sample, Series
from tests.conftest import copy_example_hosts


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-operators"])


class FakeMetrics:
    def instant(self, expr: str):
        now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
        if expr == "up":
            return [Sample(labels={"host_name": "jnk-ctl-01"}, value=1.0, at=now)]
        if "cpu" in expr:
            return [Sample(labels={"host_name": "jnk-ctl-01", "cpu": "0"}, value=42.5, at=now)]
        if "memory" in expr:
            return [Sample(labels={"host_name": "jnk-ctl-01"}, value=61.0, at=now)]
        if "filesystem" in expr or "disk" in expr:
            return [Sample(labels={"host_name": "jnk-ctl-01", "mountpoint": "/"}, value=73.0, at=now)]
        if "postgresql_backends" in expr:
            return [Sample(labels={"sentinel_component": "jenkins/db"}, value=14.0, at=now)]
        if "poller_breaker_open" in expr:
            return [Sample(labels={"kind": "url", "target": "https://x"}, value=1.0, at=now)]
        return []

    def range(self, expr: str, start, end, step_seconds: int):
        now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
        return [Series(labels={"sentinel_component": "jenkins/db"}, points=[(now, 10.0)])]


class FakeLogs:
    def search(self, q):
        return [
            LogLine(
                at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
                app="jenkins",
                component="jenkins/controller-1",
                host="jnk-ctl-01",
                level="ERROR",
                message="Agent disconnected",
                attributes={},
            )
        ]


def test_hosts_apps_databases_platform_and_ping(tmp_path):
    inv_dir = tmp_path / "inv"
    (inv_dir / "apps").mkdir(parents=True)
    (inv_dir / "shared.yaml").write_text(
        (Path(__file__).parents[3] / "fixtures/inventory-example/shared.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (inv_dir / "apps" / "jenkins.yaml").write_text(
        (Path(__file__).parents[3] / "fixtures/inventory-example/apps/jenkins.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    copy_example_hosts(inv_dir / "apps")
    app = create_app(
        Settings(
            environment="staging",
            inventory_dir=inv_dir,
            database_url=f"sqlite:///{tmp_path / 'skel.db'}",
            ui_max_phase=3,
        ),
        directory=FakeDir(),
        metrics=FakeMetrics(),
        log_store=FakeLogs(),
    )
    c = TestClient(app)
    assert c.get("/api/ping").json()["ui_max_phase"] == 3

    c.post("/api/auth/login", json={"username": "op", "password": "pw"})

    hosts = c.get("/api/hosts").json()["hosts"]
    ctl = next(h for h in hosts if h["host"] == "jnk-ctl-01")
    assert ctl["cpu_pct"] == 42.5
    assert ctl["mem_pct"] == 61.0
    assert ctl["worst_disk_pct"] == 73.0

    host_detail = c.get("/api/hosts/jnk-ctl-01").json()
    assert len(host_detail["cpu_per_core"]) == 1
    assert host_detail["logs"][0]["message"] == "Agent disconnected"
    assert host_detail["fix_actions"][0]["disabled"] is False

    dbs = c.get("/api/databases").json()["databases"]
    assert dbs[0]["connections"] == 14.0
    db_detail = c.get("/api/databases/jenkins/db").json()
    assert len(db_detail["series"]["connections"]) == 1

    plat = c.get("/api/platform").json()
    assert plat["postgres_up"] is True
    assert len(plat["breakers"]) == 1
