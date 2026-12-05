from datetime import timedelta
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.alerts.rules import AlertRuleRow
from sentinel.approvals.requests import RequestRow
from tests.e2e.conftest import login_as


def test_flow_b_incident_queued_when_snow_down_then_sent_once(e2e):
    with Session(e2e.app.state.engine) as s:
        s.add(
            AlertRuleRow(
                id="jnk-url-down-b",
                name="Jenkins URL down",
                kind="threshold",
                query='url_up{sentinel_component="jenkins/url"}',
                op="<",
                threshold=1.0,
                for_s=0,
                severity="critical",
                scope={"app": "jenkins", "component": "jenkins/url"},
                notify=["ops@corp.local"],
                all_of=[],
            )
        )
        s.commit()

    # 1. URL failure + tick -> correlate creates pending P2 incident request
    e2e.url_state["status"] = 503
    e2e.scheduler.tick()

    with Session(e2e.app.state.engine) as s:
        reqs = s.scalars(select(RequestRow).where(RequestRow.kind == "incident")).all()
        assert len(reqs) == 1
        req_id = reqs[0].id
        assert reqs[0].priority == 2
        assert reqs[0].state == "pending"

    # 2. ServiceNow is down -> Operator then Manager approve -> queued
    e2e.snow.down = True
    c = TestClient(e2e.app)
    login_as(c, "operator")
    r1 = c.post(f"/api/approvals/{req_id}/approve")
    assert r1.status_code == 200
    assert r1.json()["state"] == "pending"

    login_as(c, "manager")
    r2 = c.post(f"/api/approvals/{req_id}/approve")
    assert r2.status_code == 200
    assert r2.json()["incident_state"] == "queued"

    # 3. Two job ticks while down -> 0 incidents
    for _ in range(2):
        e2e.clock[0] += timedelta(minutes=5)
        e2e.scheduler.tick()
    assert len(e2e.snow.created) == 0

    # 4. ServiceNow comes back -> 3 ticks -> exactly 2 incidents and 1 link, state=sent
    e2e.snow.down = False
    for _ in range(3):
        e2e.clock[0] += timedelta(minutes=10)
        e2e.scheduler.tick()

    assert len(e2e.snow.created) == 2
    assert len(e2e.snow.links) == 1
    with Session(e2e.app.state.engine) as s:
        assert s.get(RequestRow, req_id).state == "sent"
