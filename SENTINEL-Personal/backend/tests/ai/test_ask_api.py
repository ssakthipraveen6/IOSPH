import json
from pathlib import Path
import httpx
from fastapi.testclient import TestClient

from sentinel.ai.client import AiClient
from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from tests.conftest import copy_example_hosts


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_post_ask_uses_read_only_tools_and_ai_client(tmp_path):
    inv_dir = tmp_path / "inv"
    (inv_dir / "apps").mkdir(parents=True)
    (inv_dir / "apps" / "jenkins.yaml").write_text(
        (Path(__file__).parents[3] / "fixtures/inventory-example/apps/jenkins.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    copy_example_hosts(inv_dir / "apps")

    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": json.dumps({"tool": "list_apps", "args": {}})}}]},
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps({"text": "Found jenkins."})}}]},
        )

    settings = Settings(environment="staging", inventory_dir=inv_dir, database_url=f"sqlite:///{tmp_path / 'a.db'}")
    ai = AiClient("https://ai.local/v1", "m", "k", http=httpx.Client(transport=httpx.MockTransport(handler)))
    c = TestClient(create_app(settings, directory=FakeDir(), ai_client=ai))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    csrf = c.cookies.get("sentinel_csrf", "")

    r = c.post("/api/ask", json={"question": "Which apps are monitored?"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    body = r.json()
    assert body["text"] == "Found jenkins."
    assert body["sources"] == [{"tool": "list_apps", "args": {}}]


def test_ask_audit_writes_rows_per_call_and_masks_ips(tmp_path):
    from sqlalchemy import select
    from sentinel.audit import AuditEvent

    inv_dir = tmp_path / "inv"
    (inv_dir / "apps").mkdir(parents=True)
    (inv_dir / "apps" / "jenkins.yaml").write_text(
        (Path(__file__).parents[3] / "fixtures/inventory-example/apps/jenkins.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    copy_example_hosts(inv_dir / "apps")

    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"tool": "list_apps", "args": {}})}}]})
        if calls == 2:
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"tool": "list_problems", "args": {}})}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"text": "All good."})}}]})

    settings = Settings(environment="staging", inventory_dir=inv_dir, database_url=f"sqlite:///{tmp_path / 'audit_ask.db'}")
    ai = AiClient("https://ai.local/v1", "m", "k", http=httpx.Client(transport=httpx.MockTransport(handler)))
    app = create_app(settings, directory=FakeDir(), ai_client=ai)
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    csrf = c.cookies.get("sentinel_csrf", "")

    r = c.post("/api/ask", json={"question": "Check 10.20.30.40"}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200

    with app.state.session_factory() as s:
        events = s.scalars(select(AuditEvent)).all()
    ask_rows = [e for e in events if e.action == "ai.ask"]
    ans_rows = [e for e in events if e.action == "ai.ask.answer"]
    assert len(ask_rows) == 3
    assert len(ans_rows) == 1
    for e in ask_rows + ans_rows:
        assert "10.20.30.40" not in str(e.detail)
