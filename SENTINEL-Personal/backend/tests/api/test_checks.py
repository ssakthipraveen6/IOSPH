import httpx
from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.stores.metrics import MetricsClient
from tests.inventory.conftest import write_app


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_checks_includes_url_and_custom_and_success_pct(tmp_path):
    write_app(
        tmp_path,
        "jenkins",
        extra_components=[
            {"id": "web", "kind": "url", "name": "Web", "owner_group": "dev"},
            {"id": "lic", "kind": "custom_check", "name": "Licence", "owner_group": "dev"},
        ],
    )

    def handler(req: httpx.Request) -> httpx.Response:
        from urllib.parse import parse_qs

        q = req.url.params.get("query") or parse_qs(req.content.decode()).get("query", [""])[0]
        if "avg_over_time" in q:
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {
                        "result": [
                            {
                                "metric": {"sentinel_component": "jenkins/web"},
                                "value": [1764400180, "75.0"],
                            }
                        ]
                    },
                },
            )
        return httpx.Response(200, json={"status": "success", "data": {"result": []}})

    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)))
    c = TestClient(create_app(settings, directory=FakeDir(), metrics=metrics))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})

    checks = c.get("/api/checks").json()["checks"]
    kinds = {ch["kind"] for ch in checks}
    assert kinds == {"url", "custom_check"}
    web = next(ch for ch in checks if ch["id"] == "jenkins/web")
    assert web["success_24h_pct"] == 75.0
