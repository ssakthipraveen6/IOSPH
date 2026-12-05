from datetime import datetime, timezone
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.audit import AuditEvent
from sentinel.stores.logs import LogLine
from tests.e2e.conftest import login_as


def test_flow_e_logs_and_ask_with_redacted_audit(e2e):
    e2e.clickhouse.lines.append(
        LogLine(
            at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
            app="jenkins",
            component="jenkins/controller-1",
            host="jnk-ctl-01",
            level="WARN",
            message="Executor disconnected from 10.99.88.77",
            attributes={},
        )
    )
    e2e.scheduler.tick()

    c = TestClient(e2e.app)
    login_as(c, "viewer")

    logs = c.get("/api/logs", params={"app": "jenkins"}).json()
    assert any("10.99.88.77" in l["message"] for l in logs["lines"])

    ask_r = c.post("/api/ask", json={"question": "is Jenkins healthy? Check 10.99.88.77"})
    assert ask_r.status_code == 200
    body = ask_r.json()
    assert body["sources"] == [{"tool": "app_health", "args": {"app_id": "jenkins"}}]
    assert "app_health" in body["text"]

    with Session(e2e.app.state.engine) as s:
        ask_events = [e for e in s.scalars(select(AuditEvent)).all() if e.action == "ai.ask"]
        assert len(ask_events) >= 1
        for ev in ask_events:
            assert "10.99.88.77" not in str(ev.detail)
