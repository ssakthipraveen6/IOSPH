from fastapi.testclient import TestClient

from sentinel.auth.ldap import BadCredentials, DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app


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


def test_report_schedules_falls_back_to_env_and_put_is_admin_only(tmp_path):
    env_sched = [{"kind": "weekly", "day": 1, "hour": 8, "minute": 30, "timezone": "UTC"}]
    app = create_app(
        Settings(
            environment="staging",
            inventory_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'reports.db'}",
            directory="fake",
            report_schedules=env_sched,
            report_recipients=["ops@example.com"],
        )
    )
    app.state.directory = _FakeDir()
    client = TestClient(app)

    _login(client, "viewer1")
    r0 = client.get("/api/reports")
    assert r0.status_code == 200
    assert r0.json()["schedules"] == env_sched
    assert r0.json()["recipients"] == ["ops@example.com"]

    # Viewer cannot PUT
    r_deny = client.put(
        "/api/reports/schedules",
        json={"schedules": [{"kind": "monthly", "day": 1, "hour": 9, "minute": 0, "timezone": "UTC"}]},
    )
    assert r_deny.status_code == 403

    # Admin can PUT and saved section overrides env
    _login(client, "admin1")
    new_sched = [{"kind": "monthly", "day": 15, "hour": 10, "minute": 0, "timezone": "UTC"}]
    r_ok = client.put("/api/reports/schedules", json={"schedules": new_sched})
    assert r_ok.status_code == 200
    assert r_ok.json()["schedules"] == new_sched

    r1 = client.get("/api/reports")
    assert r1.status_code == 200
    assert r1.json()["schedules"] == new_sched
