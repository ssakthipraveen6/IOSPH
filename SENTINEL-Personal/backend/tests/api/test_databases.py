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


def test_database_with_no_recent_data_is_no_data(tmp_path):
    write_app(tmp_path, "jenkins", extra_components=[{"id": "db", "kind": "database", "name": "DB", "owner_group": "dba"}])
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "success", "data": {"result": []}}))))
    c = TestClient(create_app(settings, directory=FakeDir(), metrics=metrics))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})

    dbs = c.get("/api/databases").json()["databases"]
    assert dbs[0]["id"] == "jenkins/db"
    assert dbs[0]["status"] == "no_data"
