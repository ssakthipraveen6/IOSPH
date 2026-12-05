import httpx
from fastapi.testclient import TestClient

from sentinel.ai.client import AiClient
from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_explain_503_when_ai_unavailable(tmp_path):
    def handler(_req):
        raise httpx.ConnectError("down")

    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    ai = AiClient("https://ai.local/v1", "m", "k", http=httpx.Client(transport=httpx.MockTransport(handler)))
    c = TestClient(create_app(settings, directory=FakeDir(), ai_client=ai))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    csrf = c.cookies.get("sentinel_csrf", "")

    r = c.post("/api/explain", json={"kind": "problem", "id": "p1"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 503
    assert r.json()["error"] == "AI unavailable, try again"


def test_explain_includes_metrics_logs_and_changes_in_context(tmp_path):
    from datetime import datetime, timezone
    from sentinel.itsm.models import ChangeRow
    from sentinel.stores.logs import LogLine
    from sentinel.stores.metrics import Sample

    captured = []

    def handler(req: httpx.Request) -> httpx.Response:
        import json as _json
        captured.append(_json.loads(req.content.decode()))
        return httpx.Response(200, json={"choices": [{"message": {"content": "Root cause: deploy"}}]})

    class FakeMetrics:
        def instant(self, q):
            return [Sample(labels={"sentinel_component": "jenkins/c1"}, value=0.0, at=datetime.now(timezone.utc), name="up")]

    class FakeLogs:
        def search(self, q):
            return [LogLine(at=datetime.now(timezone.utc), app="jenkins", component="c1", host="h1", level="ERROR", message="OOMKilled", attributes={})]

    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'e.db'}")
    ai = AiClient("https://ai.local/v1", "m", "k", http=httpx.Client(transport=httpx.MockTransport(handler)))
    app = create_app(settings, directory=FakeDir(), metrics=FakeMetrics(), log_store=FakeLogs(), ai_client=ai)
    with app.state.session_factory() as s:
        s.add(ChangeRow(number="CHG001", ci="CI-1", short_description="Upgrade Jenkins", state="Implement",
                        planned_start=datetime.now(timezone.utc)))
        s.commit()

    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    csrf = c.cookies.get("sentinel_csrf", "")
    r = c.post("/api/explain", json={"kind": "app", "id": "jenkins"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    user_msg = captured[0]["messages"][1]["content"]
    assert "OOMKilled" in user_msg
    assert "CHG001" in user_msg
    assert "jenkins/c1" in user_msg


def test_explain_component_context_excludes_other_component_logs(tmp_path):
    from datetime import datetime, timezone
    from sentinel.stores.logs import LogLine

    captured = []

    def handler(req: httpx.Request) -> httpx.Response:
        import json as _json
        captured.append(_json.loads(req.content.decode()))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    class ScopedLogs:
        def search(self, q):
            all_lines = [
                LogLine(at=datetime.now(timezone.utc), app="jenkins", component="jenkins/controller-1", host="h1", level="ERROR", message="ERR_COMP_A", attributes={}),
                LogLine(at=datetime.now(timezone.utc), app="jenkins", component="jenkins/controller-2", host="h2", level="ERROR", message="ERR_COMP_B", attributes={}),
            ]
            return [l for l in all_lines if q.component is None or l.component == q.component]

    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'es.db'}")
    ai = AiClient("https://ai.local/v1", "m", "k", http=httpx.Client(transport=httpx.MockTransport(handler)))
    app = create_app(settings, directory=FakeDir(), log_store=ScopedLogs(), ai_client=ai)
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    csrf = c.cookies.get("sentinel_csrf", "")
    r = c.post("/api/explain", json={"kind": "component", "id": "jenkins/controller-1"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    user_msg = captured[0]["messages"][1]["content"]
    assert "ERR_COMP_A" in user_msg
    assert "ERR_COMP_B" not in user_msg
