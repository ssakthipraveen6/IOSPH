"""Tests for Plan 9 Task 2: Agent fleet health."""
from datetime import datetime, timedelta, timezone
import time

from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.fleet import compute_fleet_states
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component, NodeGroup
from sentinel.main import create_app
from sentinel.stores.metrics import Sample
from sentinel.switches import Switches


def _now() -> datetime:
    return datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


class _FakeMetrics:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def instant(self, query: str) -> list[Sample]:
        if "timestamp(" in query:  # last-seen query over the host metrics
            return [
                Sample(labels={"host_name": "h-reporting"}, value=float((self.now - timedelta(minutes=1)).timestamp()), at=self.now - timedelta(minutes=1), name="ts"),
                Sample(labels={"host_name": "h-silent"}, value=float((self.now - timedelta(minutes=15)).timestamp()), at=self.now - timedelta(minutes=15), name="ts"),
                Sample(labels={"host_name": "h-unknown"}, value=float((self.now - timedelta(minutes=1)).timestamp()), at=self.now - timedelta(minutes=1), name="ts"),
            ]
        if "otelcol_process_uptime" in query:
            return [
                Sample(labels={"host_name": "h-reporting", "service_version": "0.99.0", "sentinel_agent_config_hash": "badhash"}, value=100.0, at=self.now, name="otelcol_process_uptime"),
            ]
        if "sentinel_probe_up" in query:
            return [
                Sample(labels={"host_name": "h-reporting", "sentinel_probe_version": "1.0.0"}, value=1.0, at=self.now, name="sentinel_probe_up"),
            ]
        return []


def test_fleet_states_drift_and_disabled_app():
    now = _now()
    app_on = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        components=[
            Component(id="ctl", kind="server", name="Ctl", owner_group="devops", hosts=["h-reporting", "h-silent", "h-never"]),
        ],
    )
    app_off = AppFile(
        app="oldapp",
        name="Old",
        owner_group="devops",
        snow_ci="CI-OLD",
        enabled=False,
        components=[Component(id="srv", kind="server", name="Srv", owner_group="devops", hosts=["h-off"])],
    )
    inv = Inventory(
        apps={"jenkins": app_on, "oldapp": app_off},
        components={"jenkins/ctl": app_on.components[0], "oldapp/srv": app_off.components[0]},
    )
    sw = Switches({}, {}, inv, now)
    rows = compute_fleet_states(
        inv,
        _FakeMetrics(now),
        now,
        switches=sw,
        pinned_agent_version="0.114.0",
        expected_hash_fn=lambda _h: "goodhash",
    )
    by_host = {r.host: r for r in rows}

    assert by_host["h-reporting"].state == "reporting"
    assert by_host["h-reporting"].version_drift is True
    assert by_host["h-reporting"].config_drift is True
    assert by_host["h-reporting"].probe_version == "1.0.0"

    assert by_host["h-silent"].state == "silent"
    assert by_host["h-never"].state == "never_reported"
    assert by_host["h-unknown"].state == "unknown_host"
    assert "h-off" not in by_host


def test_fleet_1200_hosts_under_1s():
    now = _now()
    hosts = [f"srv-{i:04d}.example.internal" for i in range(1200)]
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        node_groups=[NodeGroup(id="pool", name="Pool", role="build_agent", expected_count=1200, discovery="hosts", hosts=hosts, owner_group="devops")],
    )
    inv = Inventory(apps={"jenkins": app})
    sw = Switches({}, {}, inv, now)

    class _EmptyMetrics:
        def instant(self, query: str):
            return []

    t0 = time.perf_counter()
    rows = compute_fleet_states(inv, _EmptyMetrics(), now, switches=sw)
    elapsed = time.perf_counter() - t0
    assert len(rows) == 1200
    assert elapsed < 1.0, f"1200 hosts took {elapsed:.2f}s"


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_fleet_api_contract(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True)
    (apps_dir / "jenkins.yaml").write_text(
        """
schema: 2
app: jenkins
name: Jenkins
owner_group: devops
snow_ci: CI-JNK
components:
  - id: ctl
    kind: server
    name: Ctl
    owner_group: devops
    hosts: ["h-reporting", "h-never"]
""",
        encoding="utf-8",
    )
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=_FakeDir(), metrics=_FakeMetrics(_now())))
    c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})

    r = c.get("/api/fleet")
    assert r.status_code == 200
    body = r.json()
    assert "totals" in body
    assert "versions" in body
    assert "hosts" in body
