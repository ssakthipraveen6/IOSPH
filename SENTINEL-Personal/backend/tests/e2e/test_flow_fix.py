from datetime import datetime, timezone
import time
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.approvals.requests import RequestRow
from sentinel.audit import AuditEvent
from tests.e2e.conftest import login_as


def _poll_done(client: TestClient, run_id: str) -> dict:
    for _ in range(30):
        st = client.get(f"/api/actions/runs/{run_id}").json()
        if st["state"] != "running":
            return st
        time.sleep(0.02)
    raise AssertionError("Run did not finish in time")


def test_flow_c_fix_run_single_rate_limit_and_audit(e2e):
    c = TestClient(e2e.app)

    def _cycle():
        login_as(c, "operator")
        req = c.post(
            "/api/actions/request",
            json={"component_id": "jenkins/controller-1", "action_id": "clear-workspace"},
        )
        assert req.status_code == 200
        req_id = req.json()["id"]

        login_as(c, "manager")
        assert c.post(f"/api/approvals/{req_id}/approve").status_code == 200
        run_r = c.post(f"/api/actions/{req_id}/run")
        return req_id, run_r

    # 1-2. First cycle -> 202, poll -> done, second run -> 409
    req1, r1 = _cycle()
    assert r1.status_code == 202
    st1 = _poll_done(c, r1.json()["run_id"])
    assert st1["state"] == "done"
    assert "cleared workspace on jnk-ctl-01" in st1["output_tail"]
    assert c.post(f"/api/actions/{req1}/run").status_code == 409

    # 3. Two more cycles succeed, 4th run within hour -> 429
    for _ in range(2):
        _, r_ok = _cycle()
        assert r_ok.status_code == 202
        _poll_done(c, r_ok.json()["run_id"])

    _, r4 = _cycle()
    assert r4.status_code == 429

    # 4. Every step is in audit
    with Session(e2e.app.state.engine) as s:
        actions = {e.action for e in s.scalars(select(AuditEvent)).all()}
        assert {"fix_action.request", "request.approve", "fix_action.run"}.issubset(actions)


def test_flow_d_off_hours_single_operator_approves_and_emails_managers(e2e):
    # 23:00 IST (Asia/Kolkata) = 17:30 UTC
    e2e.clock[0] = datetime(2026, 11, 30, 17, 30, tzinfo=timezone.utc)
    with Session(e2e.app.state.engine) as s:
        s.add(
            RequestRow(
                id="fix-off-1",
                kind="fix_action",
                subject={"component_id": "jenkins/controller-1", "action_id": "clear-workspace"},
                priority=None,
                risk="normal",
                requested_by="viewer",
                state="pending",
            )
        )
        s.commit()

    c = TestClient(e2e.app)
    login_as(c, "operator")
    r = c.post("/api/approvals/fix-off-1/approve")
    assert r.status_code == 200
    assert r.json()["state"] == "approved"
    assert len(e2e.mail) == 1
    assert e2e.mail[0][1] == ["mgr@corp.local"]
