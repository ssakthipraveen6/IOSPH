from fastapi.testclient import TestClient

from sentinel.auth.ldap import BadCredentials, DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if password != "pw":
            raise BadCredentials("bad")
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-operators"])


def _login(client: TestClient, username: str) -> None:
    r = client.post("/api/auth/login", json={"username": username, "password": "pw"})
    assert r.status_code == 200
    csrf = client.cookies.get("sentinel_csrf")
    if csrf:
        client.headers["X-CSRF-Token"] = csrf


def test_put_dashboard_by_non_owner_is_refused(tmp_path):
    app = create_app(
        Settings(
            environment="staging",
            inventory_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'dash.db'}",
            directory="fake",
        )
    )
    app.state.directory = _FakeDir()
    client = TestClient(app)

    _login(client, "alice")
    created = client.post(
        "/api/dashboards",
        json={"title": "Alice Dash", "shared": True, "panels": []},
    )
    assert created.status_code == 200
    dash_id = created.json()["id"]

    _login(client, "bob")
    put = client.put(
        f"/api/dashboards/{dash_id}",
        json={"title": "Hijacked", "shared": True, "panels": []},
    )
    assert put.status_code == 403
