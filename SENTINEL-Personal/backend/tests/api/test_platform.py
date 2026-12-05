import time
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


def test_job_overdue_is_critical_and_host_without_data_is_no_agent(tmp_path):
    write_app(tmp_path, "jenkins", extra_components=[{"id": "c1", "kind": "server", "name": "C1", "owner_group": "dev", "hosts": ["jnk-01"]}])
    old_ts = str(time.time() - 1000)

    def handler(req: httpx.Request) -> httpx.Response:
        from urllib.parse import parse_qs

        q = req.url.params.get("query") or parse_qs(req.content.decode()).get("query", [""])[0]
        if "sentinel_job_last_run_seconds" in q:
            return httpx.Response(
                200,
                json={"status": "success", "data": {"result": [{"metric": {"__name__": "sentinel_job_last_run_seconds", "job": "check_urls"}, "value": [1999999999, old_ts]}]}},
            )
        return httpx.Response(200, json={"status": "success", "data": {"result": []}})

    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)))
    c = TestClient(create_app(settings, directory=FakeDir(), metrics=metrics))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})

    collectors = c.get("/api/collectors").json()["collectors"]
    assert collectors[0]["host"] == "jnk-01"
    assert collectors[0]["status"] == "no agent"

    platform = c.get("/api/platform").json()
    job = next(j for j in platform["jobs"] if j["job"] == "check_urls")
    assert job["state"] == "critical"
