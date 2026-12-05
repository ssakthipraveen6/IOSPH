"""Golden journeys from the app YAML: run when due, last run stored, shown by GET /api/journeys."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import httpx

from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.journeys.runner import JourneyRun
from sentinel.journeys.schedule import last_runs, run_due
from sentinel.main import create_app

from tests.auth.test_auth_api import FakeDirectory

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)

APP_YAML = """schema: 2
app: jenkins
name: Jenkins
owner_group: ops
snow_ci: CI-JNK
components:
  - {id: web, kind: url, name: Web, owner_group: ops, hosts: ["https://jenkins.corp"]}
journeys:
  - name: login
    every_s: 300
    component: web
    steps:
      - {name: Sign-in page, type: http, url: "https://jenkins.corp/login", expect_status: 200}
      - {name: Dashboard, type: http, url: "https://jenkins.corp/", expect_status: 200}
  - name: paused
    enabled: false
    steps:
      - {type: http, url: "https://jenkins.corp/x"}
"""


def _store(tmp_path: Path, text: str = APP_YAML) -> InventoryStore:
    (tmp_path / "apps").mkdir(exist_ok=True)
    (tmp_path / "apps" / "jenkins.yaml").write_text(text, encoding="utf-8")
    store = InventoryStore(tmp_path)
    return store


def _app(tmp_path: Path):
    _store(tmp_path)
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:",
                        session_secret="test-secret-key-at-least-32-chars-long")
    return create_app(settings, directory=FakeDirectory())


def _failing_runner(spec, **_kw):
    steps = [
        {"name": spec["steps"][0]["name"], "ms": 120.0, "ok": True, "state": "ok", "error": None, "attrs": {"status": 200}},
        {"name": spec["steps"][1]["name"], "ms": 80.0, "ok": False, "state": "failed", "error": "HTTP 503", "attrs": {}},
    ]
    return JourneyRun(ok=False, steps=steps, screenshot_png=b"PNG", run_id="r1", failed_step=1)


def test_inventory_rejects_duplicate_journey_names_and_unknown_components(tmp_path):
    bad = APP_YAML.replace("name: paused", "name: login").replace("component: web", "component: nope")
    res = _store(tmp_path, bad).reload()
    assert res.errors and "journeys" in res.errors[0].message


def test_due_journeys_run_once_per_interval_and_store_the_failed_step(tmp_path):
    app = _app(tmp_path)
    inv = app.state.inventory_store.current
    calls: list[str] = []

    def runner(spec, **kw):
        calls.append(spec["name"])
        assert kw["timeout_s"] == 120.0
        return _failing_runner(spec)

    with app.state.session_factory() as s, httpx.Client() as http:
        samples = run_due(s, inv, NOW, lambda _k, _v: True, http, runner=runner)
        assert calls == ["login"]  # the disabled journey does not run
        up = next(x for x in samples if x.name == "journey_up")
        assert up.value == 0.0 and up.labels == {"sentinel_app": "jenkins", "journey": "login", "sentinel_component": "jenkins/web"}
        assert "Dashboard: HTTP 503" in (up.reason or "")
        # Not due again within its interval; due once it has passed.
        assert run_due(s, inv, NOW + timedelta(seconds=120), lambda _k, _v: True, http, runner=runner) == []
        run_due(s, inv, NOW + timedelta(seconds=300), lambda _k, _v: True, http, runner=runner)
        assert calls == ["login", "login"]
        # A switched-off component skips its journeys.
        run_due(s, inv, NOW + timedelta(seconds=900), lambda k, v: not (k == "component" and v == "jenkins/web"), http, runner=runner)
        assert len(calls) == 2
        rec = last_runs(s, "jenkins")[0]
    assert rec["failed_step"] == {"id": "step-1", "name": "Dashboard", "error": "HTTP 503"}
    assert rec["duration_ms"] == 200.0


def test_api_shows_runs_failures_and_screenshot(tmp_path):
    app = _app(tmp_path)
    with app.state.session_factory() as s, httpx.Client() as http:
        run_due(s, app.state.inventory_store.current, datetime.now(timezone.utc), lambda _k, _v: True, http, runner=_failing_runner)
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})
    body = c.get("/api/journeys/jenkins").json()
    assert [r["journey"] for r in body["runs"]] == ["login"]
    assert body["runs"][0]["up"] is False and len(body["runs"][0]["steps"]) == 2
    f = body["failures"][0]
    assert (f["run_id"], f["step_id"], f["step_name"], f["has_screenshot"]) == ("r1", "step-1", "Dashboard", True)
    shot = c.get("/api/journeys/shot/r1/step-1")
    assert shot.status_code == 200 and shot.content == b"PNG"
    assert c.get("/api/journeys/shot/r1/step-0").status_code == 404
