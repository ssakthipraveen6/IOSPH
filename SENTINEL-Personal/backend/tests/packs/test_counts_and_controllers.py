"""Jenkins controllers found from the Operations Center, and app size counts (4 Dec 2026)."""
import httpx

from sentinel.inventory.models import AppFile, Component, NodeGroup
from sentinel.packs.base import pack_for
from sentinel.packs.endpoints import app_counts
from sentinel.packs.jenkins.controllers import discover_controllers
from sentinel.packs.jenkins.tab import fetch_jenkins_ops

OC_TREE = {
    "jobs": [
        {"_class": "com.cloudbees.opscenter.server.model.ManagedMaster", "name": "ctl-build", "fullName": "ctl-build",
         "online": True, "endpoint": "https://ctl-build.example.internal/"},
        {"_class": "com.cloudbees.hudson.plugins.folder.Folder", "name": "teams", "jobs": [
            {"_class": "com.cloudbees.opscenter.server.model.ConnectedMaster", "name": "ctl-release",
             "fullName": "teams/ctl-release", "online": False},
            {"_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob", "name": "not-a-controller"},
        ]},
        {"_class": "com.cloudbees.opscenter.server.model.ManagedMaster", "name": "ctl-old", "state": "STOPPED"},
    ]
}


def _app(app_id="jenkins", url="https://oc.example.internal", groups=()):
    return AppFile(app=app_id, name=app_id.title(), owner_group="devops", snow_ci="CI-X",
                   components=[Component(id="url", kind="url", name="UI", owner_group="devops", hosts=[url])],
                   node_groups=list(groups))


def _client(routes: dict):
    def handler(req: httpx.Request) -> httpx.Response:
        for key, resp in routes.items():
            if key in str(req.url):
                return resp(req) if callable(resp) else resp
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_discover_controllers_walks_folders_and_reads_status():
    http = _client({"oc.example.internal/api/json": httpx.Response(200, json=OC_TREE)})
    found = discover_controllers("https://oc.example.internal", http, {}, None)
    assert [(c.name, c.state) for c in found] == [("ctl-build", "online"), ("ctl-old", "offline"), ("teams/ctl-release", "offline")]
    assert found[0].endpoint == "https://ctl-build.example.internal"


def test_controller_group_members_come_from_the_api():
    http = _client({"oc.example.internal/api/json": httpx.Response(200, json=OC_TREE)})
    grp = NodeGroup(id="controllers", name="Controllers", role="controller", expected_count=3, owner_group="devops")
    members = pack_for("jenkins").group_members(_app(groups=[grp]), grp, http, lambda _: "tok")
    assert {m.name: m.state for m in members} == {"ctl-build": "online", "ctl-old": "offline", "teams/ctl-release": "offline"}
    assert app_counts(pack_for("jenkins"), _app(), http, lambda _: "tok") == {"controllers": 3}


def test_ops_tab_lists_detected_controllers():
    http = _client({
        "oc.example.internal/api/json": httpx.Response(200, json=OC_TREE),
        "ctl-build.example.internal/computer/api/json": httpx.Response(200, json={"busyExecutors": 2, "totalExecutors": 8, "computer": []}),
        "ctl-build.example.internal/api/json": httpx.Response(200, headers={"X-Jenkins": "2.462.3"}, json={"mode": "NORMAL"}),
    })
    res = fetch_jenkins_ops(_app(), http, lambda _: "tok")
    rows = {c["name"]: c for c in res["controllers"]}
    assert set(rows) == {"ctl-build", "ctl-old", "teams/ctl-release"}
    assert rows["ctl-build"]["executors_total"] == 8 and rows["ctl-build"]["version"] == "2.462.3"
    assert rows["teams/ctl-release"]["state"] == "offline" and rows["teams/ctl-release"]["executors_total"] is None


def test_plain_jenkins_has_no_controller_count():
    http = _client({"oc.example.internal/api/json": httpx.Response(200, json={"mode": "NORMAL", "jobs": []})})
    assert app_counts(pack_for("jenkins"), _app(), http, lambda _: "tok") == {}


def test_bitbucket_counts_repositories_across_pages():
    def repos(req: httpx.Request) -> httpx.Response:
        start = int(req.url.params.get("start", "0"))
        if start == 0:
            return httpx.Response(200, json={"values": [{}] * 1000, "isLastPage": False, "nextPageStart": 1000})
        return httpx.Response(200, json={"values": [{}] * 234, "isLastPage": True})
    http = _client({"/rest/api/1.0/repos": repos})
    assert app_counts(pack_for("bitbucket"), _app("bitbucket", "https://bb.example.internal"), http, lambda _: "t") == {"repositories": 1234}


def test_artifactory_argocd_teamcity_counts():
    http = _client({
        "/artifactory/api/repositories": httpx.Response(200, json=[{"key": "a"}, {"key": "b"}, {"key": "c"}]),
        "/api/v1/projects": httpx.Response(200, json={"items": [{"metadata": {"name": "default"}}, {"metadata": {"name": "team-a"}}]}),
        "/app/rest/projects": httpx.Response(200, json={"count": 3, "project": [{"id": "_Root"}, {"id": "A"}, {"id": "B"}]}),
    })
    assert app_counts(pack_for("artifactory"), _app("artifactory", "https://art.example.internal"), http, lambda _: "t") == {"repositories": 3}
    assert app_counts(pack_for("argocd"), _app("argocd", "https://argocd.example.internal"), http, lambda _: "t") == {"projects": 2}
    assert app_counts(pack_for("teamcity"), _app("teamcity", "https://tc.example.internal"), http, lambda _: "t") == {"projects": 2}


def test_apps_api_returns_counts(tmp_path, monkeypatch):
    from datetime import datetime, timezone

    from sentinel.packs.facts import PackFactRow
    from tests.api.test_env_toggle import PROD, _app as make_app
    from tests.api.test_validation2_fixes import _auth_client

    app = make_app(tmp_path, monkeypatch)
    s = app.state.session_factory()
    s.add(PackFactRow(app="bitbucket", kind="count", key="repositories", value="1234", detail_json="{}",
                      updated_at=datetime.now(timezone.utc)))
    s.commit()
    client = _auth_client(app)
    rows = {a["app"]: a for a in client.get("/api/apps", headers=PROD).json()["apps"]}
    assert rows["bitbucket"]["counts"][0] == {**rows["bitbucket"]["counts"][0], "label": "Repositories", "value": 1234}
    assert rows["jenkins"]["counts"] == []
    detail = client.get("/api/apps/bitbucket", headers=PROD).json()
    assert detail["counts"][0]["value"] == 1234
