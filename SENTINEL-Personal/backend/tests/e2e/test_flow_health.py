from datetime import timedelta
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertRow
from sentinel.alerts.rules import AlertRuleRow
from tests.e2e.conftest import login_as


def test_flow_a_health_url_down_rolls_up_and_alerts(e2e):
    c = TestClient(e2e.app)
    login_as(c, "viewer")

    # 1. All URLs healthy -> after a tick /api/health shows jenkins healthy
    e2e.scheduler.tick()
    h1 = c.get("/api/health").json()
    jnk1 = next(a for a in h1["apps"] if a["app_id"] == "jenkins")
    assert jnk1["status"] == "healthy"

    # Add an alert rule with for_s=180 on url_up < 1 so 3 more ticks fire and email
    with Session(e2e.app.state.engine) as s:
        s.add(
            AlertRuleRow(
                id="jnk-url-down",
                name="Jenkins URL down",
                kind="threshold",
                query='url_up{sentinel_component="jenkins/url"}',
                op="<",
                threshold=1.0,
                for_s=180,
                severity="critical",
                scope={"app": "jenkins", "component": "jenkins/url"},
                notify=["ops@corp.local"],
                all_of=[],
            )
        )
        s.commit()

    # 2. Jenkins URL starts returning 503 -> after a tick /api/health shows jenkins critical with jenkins/url
    e2e.url_state["status"] = 503
    e2e.clock[0] += timedelta(seconds=60)
    e2e.scheduler.tick()

    h2 = c.get("/api/health").json()
    jnk2 = next(a for a in h2["apps"] if a["app_id"] == "jenkins")
    assert jnk2["status"] == "critical"
    assert any(i["component_id"] == "jenkins/url" for i in h2["issues"])

    # 3. /api/topology and /api/apps/jenkins agree
    topo = c.get("/api/topology").json()
    topo_jnk = next(a for a in topo["apps"] if a["app"] == "jenkins")
    app_jnk = c.get("/api/apps/jenkins").json()
    assert topo_jnk["status"] == "critical"
    assert app_jnk["status"] == "critical"

    # 4. After 3 more ticks an alert is stored and 1 email is sent
    for _ in range(3):
        e2e.clock[0] += timedelta(seconds=60)
        e2e.scheduler.tick()

    with Session(e2e.app.state.engine) as s:
        alerts = s.scalars(select(AlertRow)).all()
        assert len(alerts) >= 1
    assert len(e2e.mail) == 1
