from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.stores.logs import LogLine, LogQuery


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


class FakeLogStore:
    def __init__(self, lines: list[LogLine]):
        self.lines = lines
        self.queries: list[LogQuery] = []

    def search(self, q: LogQuery) -> list[LogLine]:
        self.queries.append(q)
        return self.lines[: q.limit]


def test_logs_paging_and_30_day_cap(tmp_path):
    t1 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 11, 29, 9, 59, tzinfo=timezone.utc)
    store = FakeLogStore(
        [
            LogLine(t1, "jenkins", "jenkins/ctl", "h1", "ERROR", "boom1", {}),
            LogLine(t2, "jenkins", "jenkins/ctl", "h1", "WARN", "boom2", {}),
        ]
    )
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=FakeDir(), log_store=store))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})

    r = c.get("/api/logs?q=boom")
    assert r.status_code == 200
    body = r.json()
    assert len(body["lines"]) == 2
    assert body["next_before"] == "2026-11-29T09:59:00Z"
    assert store.queries[0].text == "boom"

    too_old = (datetime.now(timezone.utc) - timedelta(days=35)).isoformat()
    r_old = c.get(f"/api/logs?from={too_old}")
    assert r_old.status_code == 400
    assert "30 days" in r_old.json()["detail"]
