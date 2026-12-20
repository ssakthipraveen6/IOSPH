from datetime import datetime, timezone

from fastapi.testclient import TestClient

from sentinel.auth.session import SESSION_COOKIE, sign_session
from sentinel.inventory.models import AppFile, Component
from sentinel.main import create_app
from sentinel.stores.metrics import Sample


class EmptyMetrics:
    def write(self, samples):
        pass

    def instant(self, promql: str) -> list[Sample]:
        return []

    def range(self, promql: str, start, end, step_seconds: int = 3600) -> list[Sample]:
        return []


def _auth_client(app):
    client = TestClient(app)
    cookie = sign_session(
        {
            "username": "admin@example.com",
            "display_name": "Admin",
            "role": "admin",
            "groups": ["sentinel-admins"],
            "checked_at": datetime.now(timezone.utc).isoformat(),
        },
        app.state.settings.session_secret,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    return client


def test_screens_honest_when_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_DATABASE_URL", f"sqlite:///{tmp_path}/empty.db")
    app = create_app()
    app.state.metrics = EmptyMetrics()
    app.state.inventory_store.current.apps["jenkins"] = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="ops",
        snow_ci="CI-JNK",
        components=[Component(id="jnk-url", kind="url", name="Jenkins UI", owner_group="ops", hosts=["https://jenkins.local"])],
    )
    client = _auth_client(app)

    mgmt = client.get("/api/management").json()
    jnk_m = next(a for a in mgmt["apps"] if a["app"] == "jenkins")
    assert jnk_m["availability_pct"] is None
    assert jnk_m["requests"] is None
    assert jnk_m["state"] == "no_data"

    slos = client.get("/api/slos").json()
    jnk_s = next(s for s in slos["slos"] if s["app"] == "jenkins")
    assert jnk_s["sli"] is None
    assert jnk_s["state"] == "no_data"

    assert client.get("/api/licences").json() == {"licences": [], "certificates": [], "credentials": []}
    assert client.get("/api/versions").json() == {
        "categories": {}, "hosts": [], "charts": [], "drift": [], "eol": [], "config_drift": []
    }
    assert client.get("/api/capacity").json()["items"] == []
    assert client.get("/api/history").json() == {"incidents": []}
    assert client.get("/api/inbox").json() == {"items": []}
    assert isinstance(client.get("/api/reports").json()["schedules"], list)
