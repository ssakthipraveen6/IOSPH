from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.correlate.engine import ProblemRow
from sentinel.main import create_app


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def _row(pid, status, root, layer, alerts, started, verdict=None):
    return ProblemRow(id=pid, status=status, root=root, layer=layer, confidence=0.9, candidates=[],
                      affected_components=[root], affected_apps=[root.split("/")[0]], at_risk_apps=[],
                      started_at=started, alerts=alerts, verdict=verdict)


def test_similar_past_incidents_rank_same_component_first(tmp_path):
    (tmp_path / "apps").mkdir()
    app = create_app(Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:"), directory=FakeDir())
    now = datetime.now(timezone.utc)
    with app.state.session_factory() as s:
        s.add(_row("p-now", "open", "jenkins/db", "database", ["db-conn-high"], now))
        s.add(_row("p-old-same", "resolved", "jenkins/db", "database", ["db-conn-high"], now - timedelta(days=9), "confirmed"))
        s.add(_row("p-old-other", "resolved", "nexus/web", "network", ["latency"], now - timedelta(days=3)))
        s.add(_row("p-open-same", "open", "jenkins/db", "database", ["db-conn-high"], now - timedelta(hours=1)))
        s.add(_row("p-x", "resolved", "jenkins/<script>", "app", [], now - timedelta(days=1)))
        s.commit()
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})

    items = c.get("/api/problems/p-now/similar").json()["items"]
    ids = [i["id"] for i in items]
    assert ids[0] == "p-old-same"
    assert "same component jenkins/db" in items[0]["why"]
    assert "p-open-same" not in ids and "p-old-other" not in ids
    assert c.get("/api/problems/missing/similar").status_code == 404

    html = c.get("/api/problems/p-x/evidence").text
    assert "<script>" not in html and "&lt;script&gt;" in html
