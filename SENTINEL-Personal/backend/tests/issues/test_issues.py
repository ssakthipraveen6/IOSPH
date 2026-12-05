"""Open Jira and GitHub issues: clients, sync and GET /api/issues."""
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import sentinel.models  # noqa: F401
from sentinel.config import Settings
from sentinel.db import Base
from sentinel.inventory.loader import InventoryStore
from sentinel.issues.clients import GithubClient, IssueSourceError, JiraClient, jira_jql
from sentinel.issues.models import IssueRow
from sentinel.issues.sync import sync_issues, wanted
from sentinel.main import create_app

from tests.auth.test_auth_api import FakeDirectory

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)

APP_YAML = """schema: 2
app: jenkins
name: Jenkins
owner_group: ops
snow_ci: CI-JNK
components: []
issues:
  jira:
    project: PLAT
  github:
    repos: [corp/jenkins-lib]
    labels: [bug]
"""


def _inv(tmp_path: Path):
    (tmp_path / "apps").mkdir(exist_ok=True)
    (tmp_path / "apps" / "jenkins.yaml").write_text(APP_YAML, encoding="utf-8")
    store = InventoryStore(tmp_path)
    assert store.reload().errors == []
    return store


def _jira_issue(key: str, prio: str = "High") -> dict:
    return {"key": key, "fields": {
        "summary": f"Issue {key}", "status": {"name": "In Progress"}, "priority": {"name": prio},
        "issuetype": {"name": "Bug"}, "assignee": {"displayName": "Priya"}, "labels": ["x"],
        "created": "2026-11-30T10:00:00.000+0000", "updated": "2026-12-04T08:15:00.000+0530"}}


def _gh_issue(n: int, pr: bool = False) -> dict:
    d = {"number": n, "title": f"GH {n}", "labels": [{"name": "bug"}, {"name": "P1"}], "assignee": {"login": "dev"},
         "html_url": f"https://ghe/corp/jenkins-lib/issues/{n}", "created_at": "2026-12-01T00:00:00Z", "updated_at": "2026-12-02T00:00:00Z"}
    if pr:
        d["pull_request"] = {"url": "x"}
    return d


def test_jira_server_pages_with_start_at():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(dict(req.url.params))
        start = int(req.url.params["startAt"])
        issues = [_jira_issue(f"PLAT-{start + i}") for i in range(100 if start == 0 else 20)]
        return httpx.Response(200, json={"total": 120, "issues": issues})

    out = JiraClient("https://jira.corp", httpx.Client(transport=httpx.MockTransport(handler))).open_issues("project = PLAT", 500)
    assert len(out) == 120 and [c["startAt"] for c in calls] == ["0", "100"]
    i = out[0]
    assert (i.key, i.status, i.priority, i.kind, i.assignee) == ("PLAT-0", "In Progress", "High", "Bug", "Priya")
    assert i.url == "https://jira.corp/browse/PLAT-0"
    assert i.updated_at == datetime(2026, 12, 4, 2, 45, tzinfo=timezone.utc)


def test_jira_cloud_uses_next_page_token():
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/rest/api/3/search/jql"
        if "nextPageToken" not in req.url.params:
            return httpx.Response(200, json={"issues": [_jira_issue("A-1")], "nextPageToken": "t2", "isLast": False})
        return httpx.Response(200, json={"issues": [_jira_issue("A-2")], "isLast": True})

    out = JiraClient("https://x.atlassian.net", httpx.Client(transport=httpx.MockTransport(handler)), api="cloud").open_issues("q", 50)
    assert [i.key for i in out] == ["A-1", "A-2"]


def test_github_skips_pull_requests_and_reads_priority_label():
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.params["state"] == "open" and req.url.params["labels"] == "bug"
        return httpx.Response(200, json=[_gh_issue(1), _gh_issue(2, pr=True)])

    out = GithubClient("https://ghe/api/v3", httpx.Client(transport=httpx.MockTransport(handler))).open_issues("corp/jenkins-lib", ["bug"], 100)
    assert [(i.key, i.priority) for i in out] == [("corp/jenkins-lib#1", "P1")]


def test_refused_token_is_a_readable_error():
    client = GithubClient("https://ghe/api/v3", httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401))))
    try:
        client.open_issues("corp/x", [], 10)
    except IssueSourceError as exc:
        assert "refused the token (HTTP 401)" in str(exc)
    else:
        raise AssertionError("no error")


def test_default_jql_selects_open_issues():
    assert jira_jql("PLAT", None).startswith('project = "PLAT" AND statusCategory != Done')
    assert jira_jql(None, "filter = 123") == "filter = 123"


class _Fake:
    def __init__(self, issues=None, fail=None):
        self.issues, self.fail = issues or [], fail

    def open_issues(self, *_a):
        if self.fail:
            raise IssueSourceError(self.fail)
        return self.issues


def test_sync_replaces_rows_and_keeps_them_when_a_read_fails(tmp_path):
    store = _inv(tmp_path)
    settings = Settings(jira_url="https://jira.corp", github_api_url="https://ghe/api/v3")
    assert wanted(store.current, settings) == [("jenkins", "jira"), ("jenkins", "github")]
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    jira = JiraClient("https://jira.corp", httpx.Client())
    first = [jira._issue(_jira_issue("PLAT-1")), jira._issue(_jira_issue("PLAT-2"))]
    gh = [GithubClient._issue("corp/jenkins-lib", _gh_issue(5))]
    with Session(engine) as s:
        res = sync_issues(s, store.current, settings, NOW, lambda n: "t", clients={"jira": _Fake(first), "github": _Fake(gh)})
        assert [(r.source, r.ok, r.count) for r in res] == [("jira", True, 2), ("github", True, 1)]
        # PLAT-1 closed, GitHub down: Jira rows replaced, GitHub rows kept.
        res = sync_issues(s, store.current, settings, NOW, lambda n: "t",
                          clients={"jira": _Fake(first[1:]), "github": _Fake(fail="GitHub answered HTTP 502")})
        assert res[1].error == "GitHub answered HTTP 502"
        keys = sorted(r.key for r in s.scalars(select(IssueRow)).all())
        assert keys == ["PLAT-2", "corp/jenkins-lib#5"]
        # A switched-off source drops its rows.
        sync_issues(s, store.current, settings, NOW, lambda n: "t", is_on=lambda src: src != "github",
                    clients={"jira": _Fake(first[1:])})
        assert sorted(r.key for r in s.scalars(select(IssueRow)).all()) == ["PLAT-2"]


def test_api_lists_issues_most_urgent_first(tmp_path):
    _inv(tmp_path)
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:",
                        session_secret="test-secret-key-at-least-32-chars-long", jira_url="https://jira.corp")
    app = create_app(settings, directory=FakeDirectory())
    jira = JiraClient("https://jira.corp", httpx.Client())
    with app.state.session_factory() as s:
        sync_issues(s, app.state.inventory_store.current, settings, NOW, lambda n: "t",
                    clients={"jira": _Fake([jira._issue(_jira_issue("PLAT-1", "Low")), jira._issue(_jira_issue("PLAT-2", "Highest"))])})
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})
    body = c.get("/api/issues").json()
    assert [i["key"] for i in body["items"]] == ["PLAT-2", "PLAT-1"]
    assert body["summary"]["by_app"][0] == {"app": "jenkins", "jira": 2, "github": 0, "total": 2, "urgent": 1, "unassigned": 0, "stale": 0}
    assert body["sources"]["jira"]["configured"] is True and body["sources"]["github"]["configured"] is False
    assert body["sync"][0]["app"] == "jenkins" and body["sync"][0]["ok"] is True
    assert c.get("/api/issues", params={"app": "other"}).json()["items"] == []
