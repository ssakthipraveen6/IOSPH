from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from sentinel.auth.ldap import BadCredentials, DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.stores.metrics import Sample
from tests.inventory.conftest import write_app


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if password != "pw":
            raise BadCredentials("bad")
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


class _FakeMetrics:
    def __init__(self, instant_map, range_map):
        self._instant = instant_map
        self._range = range_map

    def instant(self, promql: str):
        return self._instant.get(promql, [])

    def range(self, promql: str, start, end, step_s: int = 3600):
        return self._range.get(promql, [])


def test_avi_nas_returns_enriched_fields(tmp_path):
    write_app(
        tmp_path,
        "jenkins",
        extra_components=[
            {"id": "vip-1", "kind": "avi_vs", "name": "Jenkins VIP", "owner_group": "net"},
            {"id": "nas-1", "kind": "nas_share", "name": "Jenkins Home NAS", "owner_group": "storage"},
        ],
    )
    app = create_app(
        Settings(
            environment="staging",
            inventory_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'avi.db'}",
            directory="fake",
        )
    )
    app.state.directory = _FakeDir()

    now = datetime.now(timezone.utc)
    app.state.metrics = _FakeMetrics(
        instant_map={
            "avi_vs_up": [Sample({"component": "jenkins/vip-1"}, 1.0, now)],
            "avi_pool_members_up": [Sample({"component": "jenkins/vip-1"}, 2.0, now)],
            "avi_pool_members_total": [Sample({"component": "jenkins/vip-1"}, 3.0, now)],
            "avi_vs_response_ms": [Sample({"component": "jenkins/vip-1"}, 45.5, now)],
            "sentinel_probe_localhost_ms": [Sample({"app": "jenkins", "host": "jnk-01"}, 5.0, now)],
            "nas_share_up": [Sample({"component": "jenkins/nas-1"}, 1.0, now)],
            "nas_used_pct": [Sample({"component": "jenkins/nas-1"}, 80.0, now)],
            "sentinel_probe_nas_ms": [Sample({"component": "jenkins/nas-1", "op": "write"}, 12.3, now)],
        },
        range_map={
            "nas_used_pct": [
                Sample({"component": "jenkins/nas-1"}, 70.0, now - timedelta(days=5)),
                Sample({"component": "jenkins/nas-1"}, 80.0, now),
            ]
        },
    )

    client = TestClient(app)
    r_login = client.post("/api/auth/login", json={"username": "v1", "password": "pw"})
    assert r_login.status_code == 200

    r = client.get("/api/avi-nas")
    assert r.status_code == 200
    body = r.json()

    vs = body["virtual_services"][0]
    assert vs["app"] == "jenkins"
    assert vs["pool_up"] == 2
    assert vs["pool_total"] == 3
    assert vs["p95_ms"] == 45.5
    assert vs["vip_vs_local_ms"] == 40.5

    nas = body["nas_shares"][0]
    assert nas["app"] == "jenkins"
    assert nas["used_pct"] == 80.0
    assert nas["latency_ms"] == 12.3
    assert nas["days_until_full"] == 10.0
