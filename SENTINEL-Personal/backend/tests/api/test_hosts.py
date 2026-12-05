from datetime import datetime, timedelta, timezone
import httpx
from fastapi.testclient import TestClient

from sentinel.forecast import days_until_limit
from sentinel.auth.ldap import BadCredentials, DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.stores.metrics import MetricsClient
from tests.inventory.conftest import write_app


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_days_until_limit_linear():
    t0 = datetime(2026, 11, 20, tzinfo=timezone.utc)
    pts = [(t0 + timedelta(days=i), 83.0 + i * 1.0) for i in range(8)]
    assert round(days_until_limit(pts), 0) == 10


def test_days_until_limit_none_when_falling():
    t0 = datetime(2026, 11, 20, tzinfo=timezone.utc)
    pts = [(t0 + timedelta(days=i), 50.0 - i * 1.0) for i in range(8)]
    assert days_until_limit(pts) is None


def test_host_not_in_inventory_flagged(tmp_path):
    write_app(tmp_path, "jenkins", extra_components=[{"id": "c1", "kind": "server", "name": "C1", "owner_group": "dev", "hosts": ["jnk-01"]}])

    def handler(req: httpx.Request) -> httpx.Response:
        from urllib.parse import parse_qs

        q = req.url.params.get("query") or parse_qs(req.content.decode()).get("query", [""])[0]
        if "up" in q:
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {"result": [{"metric": {"host_name": "rogue-host"}, "value": [1999999999, "1"]}]},
                },
            )
        return httpx.Response(200, json={"status": "success", "data": {"result": []}})

    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)))
    c = TestClient(create_app(settings, directory=FakeDir(), metrics=metrics))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})

    rows = c.get("/api/hosts").json()["hosts"]
    rogue = next(r for r in rows if r["host"] == "rogue-host")
    assert rogue["app"] is None
    assert rogue["not_in_inventory"] is True
