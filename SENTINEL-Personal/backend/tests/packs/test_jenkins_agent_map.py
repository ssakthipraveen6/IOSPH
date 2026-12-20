"""Jenkins agent map end to end against local dummy Operations Centers and controllers.

Agents connect to any controller of any OC (Praveen 19 Dec), so the map must read every OC and
every online controller, join the probe's agent-script result, and flag hosts that sit on two
controllers, point elsewhere in agent.bat, or are on no controller at all.
"""
import json
import threading
import types
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from sentinel.config import Settings
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component, NodeGroup
from sentinel.net import make_client
from sentinel.packs.jenkins import agents as agents_mod
from sentinel.packs.jenkins.tab import agent_map
from sentinel.stores.metrics import Sample, StoreUnavailable

NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


def _comp(name, labels, offline=False, idle=False):
    return {"displayName": name, "offline": offline, "temporarilyOffline": False, "idle": idle,
            "assignedLabels": [{"name": x} for x in labels]}


class _Site(BaseHTTPRequestHandler):
    site: dict = {}
    calls: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        type(self).calls.append((self.server.server_address[1], path, bool(self.headers.get("Authorization"))))
        if path == "/api/json":
            body = {"jobs": self.site.get("jobs", [])}
        elif path == "/computer/api/json":
            body = {"computer": self.site["computer"], "busyExecutors": 1, "totalExecutors": 4}
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture()
def estate():
    calls: list = []
    servers = []

    def serve(site):
        handler = type("H", (_Site,), {"site": site, "calls": calls})
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return srv.server_address[1]

    builtin = _comp("Built-In Node", ["built-in"])
    p_aps1 = serve({"computer": [builtin, _comp("win-01", ["win-build"]), _comp("win-03", ["win-build"]),
                                 _comp("win-06", ["win-build"]), _comp("lnx-01", ["linux-docker"], idle=True)]})
    p_dev1 = serve({"computer": [builtin, _comp("win-02", ["win-build"], offline=True)]})
    p_aps2 = serve({"computer": [builtin, _comp("win-03", ["win-build"])]})
    mm = "com.cloudbees.opscenter.server.model.ManagedMaster"
    p_oc1 = serve({"jobs": [{"_class": mm, "name": "aps-ctl-1", "fullName": "aps-ctl-1", "online": True,
                             "endpoint": f"http://127.0.0.1:{p_aps1}/"},
                            {"_class": "com.cloudbees.hudson.plugins.folder.Folder", "name": "teams", "jobs": [
                                {"_class": mm, "name": "dev-ctl-1", "fullName": "teams/dev-ctl-1", "online": True,
                                 "endpoint": f"http://127.0.0.1:{p_dev1}/"}]}],
                   "computer": [builtin]})
    p_oc2 = serve({"jobs": [{"_class": mm, "name": "aps-ctl-2", "fullName": "aps-ctl-2", "online": True,
                             "endpoint": f"http://127.0.0.1:{p_aps2}/"},
                            {"_class": mm, "name": "dev-ctl-9", "fullName": "dev-ctl-9", "online": False,
                             "endpoint": "http://127.0.0.1:9/"}],
                   "computer": [builtin, _comp("win-07", ["win-build"])]})
    yield types.SimpleNamespace(calls=calls, oc1=p_oc1, oc2=p_oc2, aps1=p_aps1, dev1=p_dev1, aps2=p_aps2)
    for s in servers:
        s.shutdown()


class _Metrics:
    def __init__(self, data):
        self.data = data

    def instant(self, q, extra_filters=None, time=None):
        return [s for s in self.data if s.name == q]


class _Writer:
    def __init__(self):
        self.samples = []

    def write(self, s):
        self.samples.extend(s)


def _run(estate, monkeypatch):
    from sentinel.jobs import estate_jobs

    monkeypatch.setattr(estate_jobs, "get_secret", lambda name: "svc-ro:dummy-token")
    app = AppFile(
        app="jenkins", name="Jenkins", owner_group="ops", snow_ci="CI",
        components=[
            Component(id="oc-emea", kind="url", role="operations_center", name="OC EMEA", owner_group="ops",
                      hosts=[f"http://127.0.0.1:{estate.oc1}"], secret="jenkins-api-token"),
            Component(id="oc-apac", kind="url", role="operations_center", name="OC APAC", owner_group="ops",
                      hosts=[f"http://127.0.0.1:{estate.oc2}"], secret="jenkins-api-token"),
        ],
        node_groups=[
            NodeGroup(id="win-build", name="Win", role="build_agent", os="windows", expected_count=8, discovery="pack",
                      owner_group="ops", hosts=[f"win-0{i}" for i in range(1, 9)]),
            NodeGroup(id="linux-docker", name="Linux", role="build_agent", os="linux", expected_count=1,
                      discovery="pack", owner_group="ops"),
        ],
    )
    settings = Settings(jenkins_poll_workers=3, jenkins_tier_patterns={"aps": "aps-prod", "dev": "dev"})
    probe = [Sample({"host_name": h, "controller_url": url, "agent": h}, 1.0, NOW, "sentinel_probe_jenkins_agent_file_ok")
             for h, url in (("win-04", f"http://127.0.0.1:{estate.dev1}"),
                            ("win-06", f"http://127.0.0.1:{estate.dev1}"),
                            ("win-01", f"http://127.0.0.1:{estate.aps1}/"))]
    store = types.SimpleNamespace(current=Inventory(apps={"jenkins": app}))
    w = _Writer()
    ctx = types.SimpleNamespace(writer=w, inventory_store=store, settings=settings, now=NOW, metrics=_Metrics(probe),
                                engine=None, make_http=lambda: make_client(settings, timeout=10.0), state={})
    agents_mod._cache.clear()
    estate_jobs._groups(ctx)
    agents_mod.configure(Settings())  # back to defaults for other tests
    return w.samples


def test_agent_map_reads_every_oc_and_controller_and_flags_problems(estate, monkeypatch):
    samples = _run(estate, monkeypatch)
    asg = {s.labels["agent_host"]: s.labels for s in samples
           if s.name == "jenkins_agent_assignment" and s.labels["group"] == "win-build"}
    assert sorted(asg) == [f"win-0{i}" for i in range(1, 9)]
    assert (asg["win-01"]["controller"], asg["win-01"]["source"], asg["win-01"]["tier"]) == ("aps-ctl-1", "api", "aps-prod")
    assert (asg["win-02"]["controller"], asg["win-02"]["state"]) == ("teams/dev-ctl-1", "offline")
    assert asg["win-03"]["state"] == "mismatch"                     # on two controllers
    assert (asg["win-04"]["state"], asg["win-04"]["controller"]) == ("configured_not_connected", "teams/dev-ctl-1")
    assert asg["win-05"]["state"] == "unassigned"
    assert asg["win-06"]["state"] == "mismatch"                     # API and agent.bat disagree
    assert (asg["win-07"]["controller"], asg["win-07"]["oc"]) == ("oc-apac", "oc-apac")
    lnx = [s.labels["agent_host"] for s in samples if s.name == "jenkins_agent_assignment" and s.labels["group"] == "linux-docker"]
    assert lnx == ["lnx-01"]


def test_group_counts_once_per_agent_and_no_double_polling(estate, monkeypatch):
    samples = _run(estate, monkeypatch)
    members = {s.labels["state"]: s.value for s in samples if s.name == "sentinel_group_members" and s.labels["group"] == "win-build"}
    assert sum(members.values()) == 5 and members["offline"] == 1   # win-03 counted once
    computer_reads = sorted(p for p, path, _ in estate.calls if path == "/computer/api/json")
    assert computer_reads == sorted([estate.oc1, estate.oc2, estate.aps1, estate.dev1, estate.aps2])  # never the offline one
    assert all(auth for _, _, auth in estate.calls)
    assert "dummy-token" not in json.dumps([s.labels for s in samples])


def test_tab_agent_map_problems_first_and_honest_when_store_down(estate, monkeypatch):
    samples = _run(estate, monkeypatch)
    am = agent_map(_Metrics(samples), "jenkins")
    assert am["total"] == 9 and am["state"] == "ok"
    assert am["rows"][0]["state"] == "mismatch"
    assert {c["controller"] for c in am["by_controller"]} == {"aps-ctl-1", "teams/dev-ctl-1", "oc-apac", "unassigned"}

    class Down:
        def instant(self, q):
            raise StoreUnavailable("down")
    assert agent_map(Down(), "jenkins")["state"] == "unavailable"
    assert agent_map(None, "jenkins")["state"] == "no_data"


def test_tier_patterns_from_settings():
    agents_mod.configure(Settings(jenkins_tier_patterns={"aps": "aps-prod", "uat": "uat"}))
    try:
        assert agents_mod.tier_of("emea-aps-ctl-1") == "aps-prod"
        assert agents_mod.tier_of("uat-ctl") == "uat"
        assert agents_mod.tier_of("apsara") == "other"      # whole word only
    finally:
        agents_mod.configure(Settings())


def test_group_parent_limits_agents_to_one_oc(estate, monkeypatch):
    from sentinel.packs.base import pack_for

    app = AppFile(
        app="jenkins", name="Jenkins", owner_group="ops", snow_ci="CI",
        components=[Component(id="oc-apac", kind="url", role="operations_center", name="OC APAC", owner_group="ops",
                              hosts=[f"http://127.0.0.1:{estate.oc2}"], secret="t")],
        node_groups=[NodeGroup(id="win-build", name="Win", role="build_agent", expected_count=2, discovery="pack",
                               owner_group="ops", parent="oc-apac")],
    )
    agents_mod._cache.clear()
    with make_client(timeout=5.0) as http:
        members = pack_for("jenkins").group_members(app, app.node_groups[0], http, lambda _: "u:t")
    assert sorted(m.name for m in members) == ["win-03", "win-07"]
    assert {m.labels["oc"] for m in members} == {"oc-apac"}
