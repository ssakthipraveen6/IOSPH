from datetime import datetime, timezone
from pathlib import Path
from fastapi.testclient import TestClient

from sentinel.approvals.requests import RequestRow
from sentinel.auth.ldap import BadCredentials, DirectoryUser
from sentinel.audit import AuditEvent
from sentinel.config import Settings
from sentinel.main import create_app
from tests.conftest import copy_example_hosts


class FakeDir:
    USERS = {
        "requester": ["sentinel-operators"],
        "op1": ["sentinel-operators"],
        "mgr1": ["sentinel-managers"],
        "dual_op": ["sentinel-managers"],
    }

    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if username in self.USERS and password == "pw":
            return DirectoryUser(
                username=username,
                display_name=username,
                email=f"{username}@corp.local",
                groups=self.USERS[username],
            )
        raise BadCredentials("bad")

    def groups(self, username: str) -> list[str]:
        return self.USERS.get(username, [])


def _login(c: TestClient, username: str) -> None:
    r = c.post("/api/auth/login", json={"username": username, "password": "pw"})
    assert r.status_code == 200
    c.headers["X-CSRF-Token"] = c.cookies.get("sentinel_csrf", "")


def _make_app(tmp_path, **settings_kw):
    inv_dir = tmp_path / "inv"
    (inv_dir / "apps").mkdir(parents=True)
    (inv_dir / "shared.yaml").write_text(
        (Path(__file__).parents[3] / "fixtures/inventory-example/shared.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    jnk = (Path(__file__).parents[3] / "fixtures/inventory-example/apps/jenkins.yaml").read_text(encoding="utf-8")
    if "region:" not in jnk:
        jnk = "region: Asia/Kolkata\n" + jnk
    (inv_dir / "apps" / "jenkins.yaml").write_text(jnk, encoding="utf-8")
    copy_example_hosts(inv_dir / "apps")
    return create_app(
        Settings(
            environment="staging",
            inventory_dir=inv_dir,
            database_url=f"sqlite:///{tmp_path / 'appr.db'}",
            directory="fake",
            secret_provider="env",
            **settings_kw,
        ),
        directory=FakeDir(),
    )


def test_off_hours_vs_business_hours_in_owner_region(tmp_path):
    app = _make_app(tmp_path, manager_emails=["mgr@corp.local"])
    notices: list[tuple] = []
    app.state.notify_managers = lambda msg, recips: notices.append((msg, recips))

    with app.state.session_factory() as s:
        s.add(
            RequestRow(
                id="r-off",
                kind="fix_action",
                subject={"component_id": "jenkins/controller-1", "action_id": "clear-workspace"},
                priority=None,
                risk="normal",
                requested_by="requester",
                state="pending",
            )
        )
        s.add(
            RequestRow(
                id="r-biz",
                kind="fix_action",
                subject={"component_id": "jenkins/controller-1", "action_id": "clear-workspace"},
                priority=None,
                risk="normal",
                requested_by="requester",
                state="pending",
            )
        )
        s.commit()

    c = TestClient(app)
    _login(c, "op1")

    # 22:00 IST = 16:30 UTC (off-hours in Asia/Kolkata)
    app.state.clock = lambda: datetime(2026, 11, 30, 16, 30, tzinfo=timezone.utc)
    r_off = c.post("/api/approvals/r-off/approve")
    assert r_off.status_code == 200
    assert r_off.json()["state"] == "approved"
    assert len(notices) == 1
    assert notices[0][1] == ["mgr@corp.local"]

    # 11:00 IST = 05:30 UTC (Monday business hours in Asia/Kolkata)
    app.state.clock = lambda: datetime(2026, 11, 30, 5, 30, tzinfo=timezone.utc)
    r_biz = c.post("/api/approvals/r-biz/approve")
    assert r_biz.status_code == 200
    assert r_biz.json()["state"] == "pending"

    _login(c, "mgr1")
    r_biz2 = c.post("/api/approvals/r-biz/approve")
    assert r_biz2.status_code == 200
    assert r_biz2.json()["state"] == "approved"


def test_override_requires_10_char_reason_and_notifies_managers(tmp_path):
    app = _make_app(tmp_path, manager_emails=["mgr@corp.local"])
    notices: list[tuple] = []
    app.state.notify_managers = lambda msg, recips: notices.append((msg, recips))

    with app.state.session_factory() as s:
        s.add(
            RequestRow(
                id="r-ovr",
                kind="fix_action",
                subject={"component_id": "jenkins/controller-1", "action_id": "clear-workspace"},
                priority=None,
                risk="normal",
                requested_by="requester",
                state="pending",
            )
        )
        s.commit()

    c = TestClient(app)
    _login(c, "op1")
    r_short = c.post("/api/approvals/r-ovr/override", json={"reason": "x"})
    assert r_short.status_code == 422

    r_ok = c.post("/api/approvals/r-ovr/override", json={"reason": "Production outage mitigation"})
    assert r_ok.status_code == 200
    assert r_ok.json()["state"] == "approved"
    assert len(notices) == 1


def test_dual_approval_exclusion_list_writes_audit_flag(tmp_path):
    from sqlalchemy import select

    app = _make_app(tmp_path, dual_approval_users=["dual_op"])
    app.state.clock = lambda: datetime(2026, 11, 30, 5, 30, tzinfo=timezone.utc)

    with app.state.session_factory() as s:
        s.add(
            RequestRow(
                id="r-dual",
                kind="fix_action",
                subject={"component_id": "jenkins/controller-1", "action_id": "clear-workspace"},
                priority=None,
                risk="normal",
                requested_by="requester",
                state="pending",
            )
        )
        s.commit()

    c = TestClient(app)
    _login(c, "dual_op")
    assert c.post("/api/approvals/r-dual/approve").json()["state"] == "pending"
    assert c.post("/api/approvals/r-dual/approve").json()["state"] == "approved"

    with app.state.session_factory() as s:
        actions = [r.action for r in s.scalars(select(AuditEvent)).all()]
        assert "request.dual_flag" in actions
