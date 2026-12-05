from datetime import datetime, timedelta, timezone
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from sentinel.auth.ldap import BadCredentials, DirectoryUnavailable, DirectoryUser
from sentinel.auth.roles import Role, require_role
from sentinel.auth.session import SESSION_COOKIE, sign_session
from sentinel.config import Settings
from sentinel.main import create_app


class FakeDirectory:
    def __init__(self, down: bool = False):
        self.down = down
        self.calls = 0
        self.groups_override: dict[str, list[str]] = {}

    def authenticate(self, username: str, password: str) -> DirectoryUser:
        self.calls += 1
        if self.down:
            raise DirectoryUnavailable("LDAP unreachable")
        if password != "pw":
            raise BadCredentials("invalid")
        groups = {
            "praveen": ["sentinel-admins"],
            "op": ["sentinel-operators"],
            "viewer": ["sentinel-viewers"],
            "nogroup": ["other-team"],
        }.get(username, [])
        if username not in {"praveen", "op", "viewer", "nogroup"}:
            raise BadCredentials("unknown")
        return DirectoryUser(
            username=username,
            display_name=username.title(),
            email=f"{username}@corp.local",
            groups=groups,
        )

    def groups(self, username: str) -> list[str]:
        if self.down:
            raise DirectoryUnavailable("LDAP unreachable")
        if username in self.groups_override:
            return self.groups_override[username]
        return {"praveen": ["sentinel-admins"], "op": ["sentinel-operators"], "viewer": ["sentinel-viewers"]}.get(username, [])


def make_client(tmp_path, down: bool = False) -> TestClient:
    settings = Settings(
        environment="staging",
        inventory_dir=tmp_path,
        database_url="sqlite:///:memory:",
        session_secret="test-secret-key-at-least-32-chars-long",
    )
    app = create_app(settings, directory=FakeDirectory(down=down))

    @app.post("/api/test-operator")
    def op_only(_user=Depends(require_role(Role.operator))):
        return {"ok": True}

    return TestClient(app)


@pytest.fixture
def client(tmp_path):
    return make_client(tmp_path)


@pytest.fixture
def client_dir_down(tmp_path):
    return make_client(tmp_path, down=True)


@pytest.fixture
def client_logged_in(client):
    r = client.post("/api/auth/login", json={"username": "praveen", "password": "pw"})
    assert r.status_code == 200
    return client


@pytest.fixture
def client_viewer(tmp_path):
    c = make_client(tmp_path)
    r = c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})
    assert r.status_code == 200
    return c


def test_login_ok_sets_cookie_and_role(client):
    r = client.post("/api/auth/login", json={"username": "praveen", "password": "pw"})
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "admin"
    assert "sentinel_session" in r.cookies
    assert "sentinel_csrf" in r.cookies


def test_user_without_group_is_refused(client):
    r = client.post("/api/auth/login", json={"username": "nogroup", "password": "pw"})
    assert r.status_code == 403
    assert r.json()["error"] == "You are not in a SENTINEL group."


def test_directory_down_is_503(client_dir_down):
    r = client_dir_down.post("/api/auth/login", json={"username": "a", "password": "b"})
    assert r.status_code == 503
    assert r.json()["error"] == "Sign-in service unavailable."


def test_wrong_password_is_401(client):
    r = client.post("/api/auth/login", json={"username": "praveen", "password": "wrong"})
    assert r.status_code == 401
    assert r.json()["error"] == "Wrong username or password."


def test_sixth_failure_is_429(client):
    for _ in range(5):
        r = client.post("/api/auth/login", json={"username": "praveen", "password": "wrong"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"username": "praveen", "password": "wrong"})
    assert r.status_code == 429


def test_post_without_csrf_header_is_403(client_logged_in):
    r = client_logged_in.post("/api/test-operator")
    assert r.status_code == 403


def test_viewer_cannot_call_operator_route(client_viewer):
    csrf = client_viewer.cookies.get("sentinel_csrf")
    r = client_viewer.post("/api/test-operator", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 403


def test_injection_username_rejected_without_calling_directory(tmp_path):
    d = FakeDirectory()
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:", session_secret="x" * 32)
    c = TestClient(create_app(settings, directory=d))
    r = c.post("/api/auth/login", json={"username": "a*)(objectClass=*", "password": "pw"})
    assert r.status_code == 401
    assert d.calls == 0


def test_shared_failure_count_across_two_app_instances(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'shared.db'}"
    s = Settings(environment="staging", inventory_dir=tmp_path, database_url=db_url, session_secret="x" * 32)
    c1 = TestClient(create_app(s, directory=FakeDirectory()))
    c2 = TestClient(create_app(s, directory=FakeDirectory()))
    for _ in range(5):
        assert c1.post("/api/auth/login", json={"username": "praveen", "password": "wrong"}).status_code == 401
    assert c2.post("/api/auth/login", json={"username": "praveen", "password": "wrong"}).status_code == 429


def test_stale_cookie_rechecks_role_and_handles_directory_down(tmp_path):
    d = FakeDirectory()
    secret = "x" * 32
    s = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:", session_secret=secret)
    c = TestClient(create_app(s, directory=d))
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    token = sign_session({"username": "viewer", "display_name": "Viewer", "role": "viewer", "environments": ["staging"], "checked_at": old_ts}, secret)
    c.cookies.set(SESSION_COOKIE, token)

    # Directory down -> keeps current role
    d.down = True
    assert c.get("/api/auth/me").status_code == 200

    # Directory up, groups now empty -> 401
    d.down = False
    d.groups_override["viewer"] = []
    assert c.get("/api/auth/me").status_code == 401
