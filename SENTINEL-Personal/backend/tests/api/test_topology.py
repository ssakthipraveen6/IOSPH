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


def test_topology_layers_and_cross_app_edges(tmp_path):
    write_app(tmp_path, "artifactory", extra_components=[{"id": "vip", "kind": "avi_vs", "name": "VIP", "owner_group": "net"}])
    p = tmp_path / "apps" / "jenkins.yaml"
    p.write_text(
        """
app: jenkins
name: Jenkins
owner_group: dev
snow_ci: CI-JNK
depends_on_apps:
  - artifactory
components:
  - id: url
    kind: url
    name: URL
    owner_group: dev
  - id: ctl
    kind: server
    name: Ctl
    owner_group: dev
  - id: db
    kind: database
    name: DB
    owner_group: dba
""",
        encoding="utf-8",
    )
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "success", "data": {"result": []}}))))
    c = TestClient(create_app(settings, directory=FakeDir(), metrics=metrics))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})

    body = c.get("/api/topology").json()
    jnk = next(a for a in body["apps"] if a["app"] == "jenkins")
    assert [x["id"] for x in jnk["layers"]["edge"]] == ["jenkins/url"]
    assert [x["id"] for x in jnk["layers"]["hosts"]] == ["jenkins/ctl"]
    assert [x["id"] for x in jnk["layers"]["data"]] == ["jenkins/db"]
    assert {"from": "app:jenkins", "to": "app:artifactory"} in body["edges"]
