from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from sentinel.actions.executors import SshExecutor, WinRmExecutor
from sentinel.approvals.requests import RequestRow
from sentinel.auth.ldap import BadCredentials, DirectoryUser
from sentinel.config import Settings
from sentinel.errors import NotConfigured
from sentinel.inventory.models import FixAction
from sentinel.itsm.models import Incident
from sentinel.main import create_app
from tests.conftest import copy_example_hosts


class FakeDir:
    USERS = {
        "operator": ["sentinel-operators"],
        "manager": ["sentinel-managers"],
    }

    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if username in self.USERS and password:
            return DirectoryUser(
                username=username,
                display_name=username,
                email=f"{username}@sentinel.local",
                groups=self.USERS[username],
            )
        raise BadCredentials("bad")

    def groups(self, username: str) -> list[str]:
        return self.USERS.get(username, [])


def _login(client: TestClient, username: str) -> None:
    r = client.post("/api/auth/login", json={"username": username, "password": "pw"})
    assert r.status_code == 200
    csrf = r.json().get("csrf_token") or client.cookies.get("sentinel_csrf", "")
    client.headers["X-CSRF-Token"] = csrf


def test_approve_incident_creates_servicenow_ticket(tmp_path):
    inv_dir = tmp_path / "inv"
    (inv_dir / "apps").mkdir(parents=True)
    (inv_dir / "shared.yaml").write_text(
        (Path(__file__).parents[3] / "fixtures/inventory-example/shared.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (inv_dir / "apps" / "jenkins.yaml").write_text(
        (Path(__file__).parents[3] / "fixtures/inventory-example/apps/jenkins.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    copy_example_hosts(inv_dir / "apps")
    app = create_app(
        Settings(
            environment="staging",
            inventory_dir=inv_dir,
            database_url=f"sqlite:///{tmp_path / 'test.db'}",
            directory="fake",
            secret_provider="env",
        ),
        directory=FakeDir(),
    )

    created = []

    class FakeSnow:
        def create_incident(self, draft):
            created.append(draft)
            return Incident(
                number="INC0099999",
                sys_id="sys-99",
                state="New",
                ci=draft.cmdb_ci,
                short_description=draft.short_description,
            )

    app.state.servicenow = FakeSnow()

    with app.state.session_factory() as s:
        s.add(
            RequestRow(
                id="req-inc-1",
                kind="incident",
                subject={"cmdb_ci": "CI-JNK-01", "short_description": "Jenkins down"},
                priority=2,
                risk="normal",
                requested_by="alice",
                state="pending",
            )
        )
        s.commit()

    client = TestClient(app)
    _login(client, "operator")
    r1 = client.post("/api/approvals/req-inc-1/approve")
    assert r1.status_code == 200
    assert r1.json()["state"] == "pending"

    _login(client, "manager")
    r = client.post("/api/approvals/req-inc-1/approve")
    assert r.status_code == 200
    assert r.json()["state"] == "approved"
    assert r.json()["incident_number"] == "INC0099999"
    assert len(created) == 1


def test_run_approved_fix_action_and_rate_limit(tmp_path):
    inv_dir = tmp_path / "inv"
    (inv_dir / "apps").mkdir(parents=True)
    (inv_dir / "shared.yaml").write_text(
        (Path(__file__).parents[3] / "fixtures/inventory-example/shared.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (inv_dir / "apps" / "jenkins.yaml").write_text(
        (Path(__file__).parents[3] / "fixtures/inventory-example/apps/jenkins.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    copy_example_hosts(inv_dir / "apps")
    app = create_app(
        Settings(
            environment="staging",
            inventory_dir=inv_dir,
            database_url=f"sqlite:///{tmp_path / 'test2.db'}",
            directory="fake",
            secret_provider="env",
        ),
        directory=FakeDir(),
    )

    class FakeExec:
        def execute(self, action, host, req_id):
            return "done", f"restarted {host}"

    app.state.action_executors = {"jenkins": FakeExec(), "winrm": FakeExec(), "ssh": FakeExec()}

    client = TestClient(app)
    _login(client, "operator")
    req_resp = client.post(
        "/api/actions/request",
        json={"component_id": "jenkins/controller-1", "action_id": "clear-workspace"},
    )
    assert req_resp.status_code == 200
    req_id = req_resp.json()["id"]

    # Must be approved first
    r_unapproved = client.post(f"/api/actions/{req_id}/run")
    assert r_unapproved.status_code == 403

    # Approve by another operator (manager)
    _login(client, "manager")
    assert client.post(f"/api/approvals/{req_id}/approve").status_code == 200

    import time
    r_run = client.post(f"/api/actions/{req_id}/run")
    assert r_run.status_code == 202
    run_id = r_run.json()["run_id"]

    # Poll run status
    state = "running"
    tail = ""
    for _ in range(30):
        st = client.get(f"/api/actions/runs/{run_id}").json()
        state = st["state"]
        tail = st["output_tail"]
        if state != "running":
            break
        time.sleep(0.05)
    assert state == "done"
    assert "restarted" in tail

    # Second run on same request -> 409
    r_dup = client.post(f"/api/actions/{req_id}/run")
    assert r_dup.status_code == 409


def test_shared_breaker_across_two_app_instances(tmp_path):
    inv_dir = tmp_path / "inv"
    (inv_dir / "apps").mkdir(parents=True)
    (inv_dir / "shared.yaml").write_text(
        (Path(__file__).parents[3] / "fixtures/inventory-example/shared.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (inv_dir / "apps" / "jenkins.yaml").write_text(
        (Path(__file__).parents[3] / "fixtures/inventory-example/apps/jenkins.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    copy_example_hosts(inv_dir / "apps")
    db_url = f"sqlite:///{tmp_path / 'shared.db'}"

    class FakeExec:
        def execute(self, action, host, req_id):
            return "done", f"ok {host}"

    app1 = create_app(
        Settings(environment="staging", inventory_dir=inv_dir, database_url=db_url, directory="fake", secret_provider="env"),
        directory=FakeDir(),
    )
    app2 = create_app(
        Settings(environment="staging", inventory_dir=inv_dir, database_url=db_url, directory="fake", secret_provider="env"),
        directory=FakeDir(),
    )
    app1.state.action_executors = {"jenkins": FakeExec()}
    app2.state.action_executors = {"jenkins": FakeExec()}

    c1, c2 = TestClient(app1), TestClient(app2)

    def req_approve_run(client):
        _login(client, "operator")
        rid = client.post("/api/actions/request", json={"component_id": "jenkins/controller-1", "action_id": "clear-workspace"}).json()["id"]
        _login(client, "manager")
        assert client.post(f"/api/approvals/{rid}/approve").status_code == 200
        return client.post(f"/api/actions/{rid}/run")

    import time
    for cl in (c1, c2, c1):
        r = req_approve_run(cl)
        assert r.status_code == 202
        rid = r.json()["run_id"]
        for _ in range(30):
            if cl.get(f"/api/actions/runs/{rid}").json()["state"] != "running":
                break
            time.sleep(0.02)

    # 4th run from app2 within 1 hour -> 429
    r4 = req_approve_run(c2)
    assert r4.status_code == 429


def test_winrm_and_ssh_executors_raise_not_configured():
    fa = FixAction(id="restart", title="Restart", type="winrm", target="restart.ps1", risk="normal")
    with pytest.raises(NotConfigured):
        WinRmExecutor().execute(fa, "host1", "req-1")
    with pytest.raises(NotConfigured):
        SshExecutor().execute(fa, "host1", "req-1")
