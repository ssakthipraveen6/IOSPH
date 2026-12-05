import httpx
from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.stores.metrics import MetricsClient


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-admins"])


def test_demo_routes_match_keys_and_forbid_writes(tmp_path):
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"status": "success", "data": {"result": []}}))))
    c = TestClient(create_app(settings, directory=FakeDir(), metrics=metrics))
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    csrf = c.cookies.get("sentinel_csrf", "")

    for path in ("health", "topology", "apps", "hosts", "databases", "checks", "problems", "changes", "management", "slos", "status"):
        real_keys = set(c.get(f"/api/{path}").json().keys())
        demo_keys = set(c.get(f"/api/demo/{path}").json().keys())
        assert real_keys <= demo_keys

    w = c.post("/api/demo/inventory/reload", headers={"X-CSRF-Token": csrf})
    assert w.status_code == 403
    assert w.json()["error"] == "Demo mode is read-only"
