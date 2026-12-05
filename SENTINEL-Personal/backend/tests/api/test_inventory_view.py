from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_inventory_file_masks_passwords_but_keeps_secret_names(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True)
    (apps_dir / "jenkins.yaml").write_text(
        "app: jenkins\nname: Jenkins\nowner_group: dev\nsnow_ci: CI-1\n"
        "password: abc\ncomponents:\n  - id: vip\n    kind: avi_vs\n    name: VIP\n    owner_group: net\n    secret: avi-readonly\n",
        encoding="utf-8",
    )
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=FakeDir()))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})

    files = c.get("/api/inventory/files").json()["files"]
    assert files[0]["app"] == "jenkins"

    detail = c.get("/api/inventory/files/jenkins").json()
    assert "abc" not in detail["content"]
    assert "••••" in detail["content"]
    assert "avi-readonly" in detail["content"]
