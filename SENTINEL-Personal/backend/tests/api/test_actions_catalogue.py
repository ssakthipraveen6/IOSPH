import yaml
from fastapi.testclient import TestClient

from sentinel.auth.ldap import BadCredentials, DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from tests.inventory.conftest import write_app


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if password != "pw":
            raise BadCredentials("bad")
        groups = ["sentinel-admins"] if username == "admin1" else ["sentinel-viewers"]
        return DirectoryUser(username=username, display_name=username, email="", groups=groups)


def _login(client: TestClient, username: str) -> None:
    r = client.post("/api/auth/login", json={"username": username, "password": "pw"})
    assert r.status_code == 200
    csrf = client.cookies.get("sentinel_csrf")
    if csrf:
        client.headers["X-CSRF-Token"] = csrf


def test_actions_catalogue_respects_switches(tmp_path):
    yml_path = write_app(
        tmp_path,
        "jenkins",
        extra_components=[
            {
                "id": "controller-1",
                "kind": "server",
                "name": "Controller 1",
                "owner_group": "devops",
                "fix_actions": ["restart-jenkins"],
            }
        ],
    )
    doc = yaml.safe_load(yml_path.read_text(encoding="utf-8"))
    doc["fix_actions"] = [
        {
            "id": "restart-jenkins",
            "title": "Restart Jenkins",
            "type": "ssh",
            "risk": "normal",
            "target": "jnk-ctl-01",
        }
    ]
    yml_path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    app = create_app(
        Settings(
            environment="staging",
            inventory_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'test.db'}",
            directory="fake",
        )
    )
    app.state.directory = _FakeDir()
    client = TestClient(app)

    _login(client, "viewer1")
    r = client.get("/api/actions/catalogue")
    assert r.status_code == 200
    items = r.json()["actions"]
    assert any(a["component_id"] == "jenkins/controller-1" and a["action_id"] == "restart-jenkins" for a in items)
    sample = next(a for a in items if a["component_id"] == "jenkins/controller-1")
    assert set(sample.keys()) >= {"component_id", "app", "action_id", "title", "type", "risk", "target"}

    # Turn off the component switch -> excluded from catalogue
    _login(client, "admin1")
    off = client.put("/api/switches/component/jenkins/controller-1", json={"on": False, "reason": "testing"})
    assert off.status_code == 200

    _login(client, "viewer1")
    r2 = client.get("/api/actions/catalogue")
    assert r2.status_code == 200
    assert not any(a["component_id"] == "jenkins/controller-1" for a in r2.json()["actions"])

    # Turn component back on, turn app off -> excluded from catalogue
    _login(client, "admin1")
    client.put("/api/switches/component/jenkins/controller-1", json={"on": True})
    client.put("/api/switches/app/jenkins", json={"on": False, "reason": "testing"})

    _login(client, "viewer1")
    r3 = client.get("/api/actions/catalogue")
    assert r3.status_code == 200
    assert not any(a["app"] == "jenkins" for a in r3.json()["actions"])
