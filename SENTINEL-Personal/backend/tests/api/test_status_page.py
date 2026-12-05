from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.itsm.models import ChangeRow
from sentinel.main import create_app


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_status_page_lists_upcoming_servicenow_changes(tmp_path):
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    app = create_app(settings, directory=FakeDir())
    with app.state.session_factory() as s:
        s.add(
            ChangeRow(
                number="CHG77",
                ci="CI-1",
                short_description="Planned DB upgrade",
                state="Scheduled",
                planned_start=datetime.now(timezone.utc) + timedelta(days=2),
                planned_end=datetime.now(timezone.utc) + timedelta(days=2, hours=2),
            )
        )
        s.commit()

    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    body = c.get("/api/status").json()
    assert any(ch["number"] == "CHG77" for ch in body["planned_maintenance"])
