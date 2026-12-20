from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name="Alice", email="", groups=["sentinel-viewers"])


def test_bootstrap_returns_user_envs_and_ui_config(tmp_path):
    settings = Settings(
        environment="staging",
        environments=["prod", "staging"],
        inventory_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'boot.db'}",
        ui_max_phase=2,
        api_metrics_push=False,
    )
    c = TestClient(create_app(settings=settings, directory=_FakeDir()))
    assert c.get("/api/bootstrap").status_code == 401

    c.post("/api/auth/login", json={"username": "alice", "password": "pw"})
    r = c.get("/api/bootstrap")
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["username"] == "alice"
    assert body["environments"] == ["prod", "staging"]
    assert body["ui_max_phase"] == 2
    assert isinstance(body["views_off"], list)
    assert isinstance(body["views_off_detail"], dict)


def test_bootstrap_sends_time_zone_and_agent_thresholds(tmp_path):
    settings = Settings(
        environment="staging",
        inventory_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'boot2.db'}",
        api_metrics_push=False,
        ui_time_zone="Europe/London",
        ui_agents_warn_pct=97,
    )
    c = TestClient(create_app(settings=settings, directory=_FakeDir()))
    c.post("/api/auth/login", json={"username": "alice", "password": "pw"})
    body = c.get("/api/bootstrap").json()
    assert body["time_zone"] == "Europe/London"
    assert body["agents_warn_pct"] == 97 and body["agents_crit_pct"] == 90
