import httpx
from fastapi.testclient import TestClient

from sentinel.auth.ldap import BadCredentials, DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.stores.metrics import MetricsClient
from tests.inventory.conftest import write_app


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if password != "pw":
            raise BadCredentials("bad")
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_app_page_components_sorted_worst_first(tmp_path):
    write_app(
        tmp_path,
        "jenkins",
        extra_components=[
            {"id": "ok1", "kind": "server", "name": "OK", "owner_group": "dev"},
            {"id": "bad1", "kind": "database", "name": "Bad", "owner_group": "dba"},
        ],
    )

    def handler(req: httpx.Request) -> httpx.Response:
        if "query_range" in req.url.path:
            return httpx.Response(200, json={"status": "success", "data": {"result": []}})
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "result": [
                        {"metric": {"sentinel_component": "jenkins/ok1"}, "value": [1999999999, "0"]},
                        {"metric": {"sentinel_component": "jenkins/bad1"}, "value": [1999999999, "2"]},
                    ]
                },
            },
        )

    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)))
    c = TestClient(create_app(settings, directory=FakeDir(), metrics=metrics))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})

    body = c.get("/api/apps/jenkins").json()
    assert body["components"][0]["id"] == "jenkins/bad1"
    # Golden signals are the Jenkins pack's key signals.
    assert {"controller_heap_pct", "busy_executors_pct"} <= set(body["golden_signals"])
