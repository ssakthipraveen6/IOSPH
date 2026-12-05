import httpx

from sentinel.connectors.dynatrace import DynatraceConnector


def test_dynatrace_off_makes_no_calls():
    calls = 0

    def handler(_req):
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"problems": []})

    conn = DynatraceConnector("https://dt.local", "dt-tok", enabled=False, http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert conn.open_problems() == []
    assert calls == 0


def test_dynatrace_on_parses_problems():
    def handler(_req):
        return httpx.Response(
            200,
            json={"problems": [{"problemId": "P-1", "title": "High GC", "severityLevel": "ERROR"}]},
        )

    conn = DynatraceConnector("https://dt.local", "dt-tok", enabled=True, http=httpx.Client(transport=httpx.MockTransport(handler)), get_secret=lambda _: "tok")
    probs = conn.open_problems()
    assert len(probs) == 1
    assert probs[0].source == "From Dynatrace"


def test_dynatrace_reads_open_problems_page_by_page():
    seen: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(dict(req.url.params))
        assert req.headers["Authorization"] == "Api-Token tok"
        if "nextPageKey" not in req.url.params:
            return httpx.Response(200, json={"problems": [{
                "problemId": "-123_456V2", "displayId": "P-2612051", "title": "Response time degradation",
                "impactLevel": "SERVICES", "severityLevel": "PERFORMANCE", "status": "OPEN",
                "affectedEntities": [{"entityId": {"id": "SERVICE-1", "type": "SERVICE"}, "name": "jenkins-web"}],
                "managementZones": [{"id": "9", "name": "DevOps-Jenkins"}], "startTime": 1764921600000, "endTime": -1,
            }], "nextPageKey": "K2"})
        return httpx.Response(200, json={"problems": [{"problemId": "P-2", "title": "Other", "managementZones": []}], "nextPageKey": None})

    conn = DynatraceConnector("https://dt.corp/e/abc", "dt-tok", enabled=True, problem_selector='managementZones("DevOps")',
                              http=httpx.Client(transport=httpx.MockTransport(handler)), get_secret=lambda _: "tok")
    probs = conn.open_problems()
    assert seen[0]["problemSelector"] == 'status("open"),managementZones("DevOps")'
    assert seen[1] == {"nextPageKey": "K2"}  # nothing else with the page key
    p = probs[0]
    assert (p.display_id, p.zones, p.entities, p.started_at) == ("P-2612051", ["DevOps-Jenkins"], ["jenkins-web"], "2025-12-05T08:00:00Z")
    assert p.url == "https://dt.corp/e/abc/#problems/problemdetails;pid=-123_456V2"
    assert len(probs) == 2


def test_sync_maps_problems_to_apps_and_keeps_last_list_on_error(tmp_path):
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient

    from sentinel.config import Settings
    from sentinel.connectors.dynatrace_sync import load, sync_dynatrace
    from sentinel.main import create_app
    from tests.auth.test_auth_api import FakeDirectory

    (tmp_path / "apps").mkdir()
    (tmp_path / "apps" / "jenkins.yaml").write_text(
        "schema: 2\napp: jenkins\nname: Jenkins\nowner_group: ops\nsnow_ci: CI\ncomponents: []\n"
        "dynatrace:\n  management_zones: [devops-jenkins]\n", encoding="utf-8")
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:",
                        session_secret="test-secret-key-at-least-32-chars-long", dynatrace_url="https://dt.corp")
    app = create_app(settings, directory=FakeDirectory())
    now = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)
    ok = {"value": True}

    def handler(_req):
        if not ok["value"]:
            return httpx.Response(401)
        return httpx.Response(200, json={"problems": [
            {"problemId": "P-1", "title": "Slow", "managementZones": [{"name": "DevOps-Jenkins"}]},
            {"problemId": "P-2", "title": "Elsewhere", "managementZones": [{"name": "Payments"}]},
        ]})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    inv = app.state.inventory_store.current
    with app.state.session_factory() as s:
        assert sync_dynatrace(s, inv, settings, now, lambda _n: "tok", http)["count"] == 2
        ok["value"] = False
        status = sync_dynatrace(s, inv, settings, now, lambda _n: "tok", http)
        assert status["ok"] is False and "HTTP 401" in status["error"]
        assert [i["apps"] for i in load(s)["items"]] == [["jenkins"], []]
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})
    body = c.get("/api/dynatrace/problems", params={"app": "jenkins"}).json()
    assert body["configured"] is True and [i["id"] for i in body["items"]] == ["P-1"]
    assert body["sync"]["ok"] is False
