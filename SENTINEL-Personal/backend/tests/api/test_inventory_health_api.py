import httpx
import pytest
from fastapi.testclient import TestClient

from sentinel.audit import list_events
from sentinel.auth.ldap import BadCredentials, DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.stores.metrics import MetricsClient
from tests.inventory.conftest import write_app


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if password != "pw":
            raise BadCredentials("bad")
        groups = {"admin": ["sentinel-admins"], "op": ["sentinel-operators"]}[username]
        return DirectoryUser(username=username, display_name=username, email="", groups=groups)


def _make_client(tmp_path, metrics_status: int = 200, metrics_payload: dict | None = None) -> TestClient:
    def handler(req: httpx.Request) -> httpx.Response:
        if metrics_status >= 500:
            return httpx.Response(status_code=metrics_status)
        return httpx.Response(
            status_code=200,
            json=metrics_payload or {"status": "success", "data": {"resultType": "vector", "result": []}},
        )

    settings = Settings(
        environment="staging",
        inventory_dir=tmp_path,
        database_url="sqlite:///:memory:",
        session_secret="test-secret-key-at-least-32-chars-long",
    )
    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)))
    app = create_app(settings, directory=FakeDir(), metrics=metrics)
    return TestClient(app)


def _login(client: TestClient, username: str) -> TestClient:
    r = client.post("/api/auth/login", json={"username": username, "password": "pw"})
    assert r.status_code == 200
    return client


def csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("sentinel_csrf", "")}


@pytest.fixture
def metrics_down(tmp_path):
    write_app(tmp_path, "jenkins", deps={"db": []})
    return _login(_make_client(tmp_path, metrics_status=503), "admin")


@pytest.fixture
def client_admin(tmp_path):
    write_app(tmp_path, "jenkins", deps={"db": []})
    return _login(_make_client(tmp_path), "admin")


@pytest.fixture
def client_operator(tmp_path):
    write_app(tmp_path, "jenkins", deps={"db": []})
    return _login(_make_client(tmp_path), "op")


def test_health_when_metrics_store_down_is_no_data(metrics_down):
    body = metrics_down.get("/api/health").json()
    assert body["degraded"] is True
    assert {a["status"] for a in body["apps"]} == {"no_data"}


def test_reload_requires_admin(client_operator):
    r = client_operator.post("/api/inventory/reload", headers=csrf(client_operator))
    assert r.status_code == 403


def test_reload_is_audited(client_admin):
    r = client_admin.post("/api/inventory/reload", headers=csrf(client_admin))
    assert r.status_code == 200
    events = client_admin.get("/api/audit?limit=10").json()["events"]
    assert any(e["action"] == "inventory.reload" for e in events)


def test_inventory_lists_errors(tmp_path):
    write_app(tmp_path, "jenkins", deps={"db": []})
    (tmp_path / "apps" / "broken.yaml").write_text("app: [", encoding="utf-8")
    c = _login(_make_client(tmp_path), "admin")
    body = c.post("/api/inventory/reload", headers=csrf(c)).json()
    assert body["apps"] == 1
    assert len(body["errors"]) == 1
    assert body["errors"][0]["file"].endswith("broken.yaml")
