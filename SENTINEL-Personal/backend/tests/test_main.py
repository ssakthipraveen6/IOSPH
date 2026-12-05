from fastapi.testclient import TestClient
from sentinel.main import create_app
from sentinel.config import Settings


def test_ping_reports_environment(tmp_path):
    app = create_app(Settings(environment="staging", inventory_dir=tmp_path, session_secret="x" * 32))
    r = TestClient(app).get("/api/ping")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "environment": "staging", "environments": ["staging"], "ui_max_phase": 3}
