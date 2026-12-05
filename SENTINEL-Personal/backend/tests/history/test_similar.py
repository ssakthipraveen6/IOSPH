from datetime import datetime, timezone

from sentinel.correlate.engine import Problem
from sentinel.history.similar import HistoryIncident, similar


def test_same_component_ranks_first_and_unrelated_filtered():
    prob = Problem(
        id="p1",
        status="open",
        root="jenkins/db",
        layer="database",
        confidence=0.9,
        candidates=[],
        affected_components=["jenkins/db"],
        affected_apps=["app:jenkins"],
        at_risk_apps=[],
        started_at=datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc),
        likely_change=None,
        alerts=["r-conn"],
        folded_alerts=1,
    )
    history = [
        HistoryIncident("INC001", "jenkins/db", "database", "connection pool exhausted", "restarted pool", 15, ["r-conn"]),
        HistoryIncident("INC002", "artifactory/vip", "edge", "ssl handshake timeout", "renewed cert", 40, ["r-ssl"]),
    ]
    matches = similar(prob, history, symptoms="connection pool exhausted", rules=["r-conn"])
    assert len(matches) == 1
    assert matches[0].incident.number == "INC001"
    assert "jenkins/db" in matches[0].why
