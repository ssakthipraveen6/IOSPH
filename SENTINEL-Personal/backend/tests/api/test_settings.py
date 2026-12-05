from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-admins"])


def test_settings_hides_secrets_and_audits_changes(tmp_path):
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=FakeDir()))
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    csrf = c.cookies.get("sentinel_csrf", "")

    r = c.put(
        "/api/settings",
        json={"connections": {"ai_url": "https://ai.corp.local", "ai_key_secret": "ai-api-key", "api_key": "super-secret"}},
        headers={"X-CSRF-Token": csrf},
    )
    assert r.status_code == 200

    got = c.get("/api/settings").json()
    assert "super-secret" not in str(got)
    assert got["connections"]["ai_key_secret"] == "ai-api-key"

    events = c.get("/api/audit?limit=10").json()["events"]
    assert any(e["action"] == "settings.change" for e in events)
