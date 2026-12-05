from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        groups = {"op": ["sentinel-operators"], "v": ["sentinel-viewers"]}[username]
        return DirectoryUser(username=username, display_name=username, email="", groups=groups)


def test_dashboard_import_rejects_unknown_kind_and_viewer_cannot_edit(tmp_path):
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    app = create_app(settings, directory=FakeDir())
    op = TestClient(app)
    op.post("/api/auth/login", json={"username": "op", "password": "pw"})
    csrf_op = op.cookies.get("sentinel_csrf", "")

    bad = op.post(
        "/api/dashboards",
        json={"title": "D", "shared": True, "panels": [{"title": "P", "queries": ["up"], "kind": "pie", "unit": "%"}]},
        headers={"X-CSRF-Token": csrf_op},
    )
    assert bad.status_code == 422

    ok = op.post(
        "/api/dashboards",
        json={"title": "D", "shared": True, "panels": [{"title": "P", "queries": ["up"], "kind": "line", "unit": "%"}]},
        headers={"X-CSRF-Token": csrf_op},
    )
    assert ok.status_code == 200
    did = ok.json()["id"]

    v = TestClient(app)
    v.post("/api/auth/login", json={"username": "v", "password": "pw"})
    csrf_v = v.cookies.get("sentinel_csrf", "")
    assert len(v.get("/api/dashboards").json()["dashboards"]) == 1
    assert v.put(f"/api/dashboards/{did}", json={"title": "D2", "shared": True, "panels": []}, headers={"X-CSRF-Token": csrf_v}).status_code == 403
