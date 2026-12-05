from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from sentinel.audit import AuditEvent
from sentinel.auth.ldap import BadCredentials, DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if password != "pw":
            raise BadCredentials("bad")
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-admins"])


def test_audit_filters_and_pagination(tmp_path):
    app = create_app(
        Settings(
            environment="staging",
            inventory_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'audit.db'}",
            directory="fake",
        )
    )
    app.state.directory = _FakeDir()
    client = TestClient(app)

    r_login = client.post("/api/auth/login", json={"username": "admin1", "password": "pw"})
    assert r_login.status_code == 200

    base = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)
    with Session(app.state.engine) as s:
        s.add_all(
            [
                AuditEvent(at=base, actor="alice", action="switch.update", target="app/a", detail={"on": False}),
                AuditEvent(at=base + timedelta(minutes=1), actor="bob", action="fix_action.request", target="c/1", detail=None),
                AuditEvent(at=base + timedelta(minutes=2), actor="alice", action="fix_action.run", target="c/1", detail={"ok": True}),
            ]
        )
        s.commit()

    # actor filter
    r_actor = client.get("/api/audit", params={"actor": "alice"})
    assert r_actor.status_code == 200
    assert [e["action"] for e in r_actor.json()["events"]] == ["fix_action.run", "switch.update"]

    # action prefix filter
    r_act = client.get("/api/audit", params={"action": "fix_action."})
    assert r_act.status_code == 200
    assert [e["actor"] for e in r_act.json()["events"]] == ["alice", "bob"]

    # since / until filters
    r_range = client.get(
        "/api/audit",
        params={
            "since": (base + timedelta(seconds=30)).isoformat(),
            "until": (base + timedelta(minutes=1, seconds=30)).isoformat(),
        },
    )
    assert r_range.status_code == 200
    assert [e["actor"] for e in r_range.json()["events"]] == ["bob"]

    # limit up to 1000 allowed
    r_lim = client.get("/api/audit", params={"limit": 1000})
    assert r_lim.status_code == 200
