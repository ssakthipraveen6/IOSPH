"""Dependency map, shared-rule fix, correlation.yaml, Avi pool discovery and drift report."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from sentinel.alerts.engine import Alert
from sentinel.auth.ldap import DirectoryUser
from sentinel.collect.pollers.avi import AviController, discover_pool_members
from sentinel.config import Settings
from sentinel.correlate.engine import correlate
from sentinel.correlate.settings import CorrelationSettings
from sentinel.inventory.depmap import Link, avi_node, build_dependency_map, host_node
from sentinel.inventory.drift import compute_drift
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.loader import Inventory, InventoryStore
from sentinel.inventory.models import AppFile, Component, NodeGroup, ProbeConfig
from sentinel.inventory.shared import SharedItem
from sentinel.main import create_app

T0 = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)


def _alert(cid: str, aid: str, minutes: int = 0) -> Alert:
    return Alert(id=aid, rule_id="r", component_id=cid, started_at=T0 + timedelta(minutes=minutes), ended_at=None, severity="critical")


def _inv() -> Inventory:
    """jenkins and nexus both run a component on db-01; bitbucket uses the shared NAS; jira is unrelated."""
    shared = {"nas-emea": SharedItem(id="nas-emea", kind="nas_filer", name="NAS EMEA", owner_group="storage", snow_ci="CI-NAS")}
    apps = {
        "jenkins": AppFile(app="jenkins", name="Jenkins", owner_group="dev", snow_ci="CI-J", shared=["nas-emea"], components=[
            Component(id="db", kind="database", name="DB", owner_group="dba", hosts=["db-01"]),
            Component(id="vip", kind="avi_vs", name="VIP", owner_group="net", hosts=["jenkins-vs"]),
            Component(id="nas", kind="nas_share", name="NAS", owner_group="storage", hosts=["FILL:/vol/shared_ci"]),
        ], node_groups=[
            NodeGroup(id="ctrl", name="Controllers", role="controller", hosts=["jnk-01", "jnk-02"],
                      probe=ProbeConfig(nas_paths=["/mnt/ci"])),
        ]),
        "nexus": AppFile(app="nexus", name="Nexus", owner_group="dev", snow_ci="CI-N", components=[
            Component(id="db", kind="database", name="DB", owner_group="dba", hosts=["DB-01"]),
            Component(id="nas", kind="nas_share", name="NAS", owner_group="storage", hosts=["/vol/shared_ci/"], mounted_by=["app"]),
            Component(id="app", kind="server", name="App", owner_group="dev", hosts=["nx-01"]),
        ]),
        "bitbucket": AppFile(app="bitbucket", name="Bitbucket", owner_group="dev", snow_ci="CI-B", shared=["nas-emea"], components=[
            Component(id="url", kind="url", name="UI", owner_group="dev", hosts=["https://bb"]),
        ]),
        "jira": AppFile(app="jira", name="Jira", owner_group="dev", snow_ci="CI-JI", components=[
            Component(id="url", kind="url", name="UI", owner_group="dev", hosts=["https://jira"]),
        ]),
    }
    comps = {f"{a}/{c.id}": c for a, app in apps.items() for c in app.components}
    return Inventory(apps=apps, components=comps, shared=shared, host_ip={"jnk-03": "10.0.0.3"})


# --- 1. the shared-rule bug ---------------------------------------------------------------

def test_shared_nas_rule_does_not_swallow_unrelated_alerts():
    inv = _inv()
    alerts = [_alert("jenkins", "a1"), _alert("bitbucket/url", "a2"), _alert("jira/url", "a3")]
    probs = correlate(alerts, DependencyGraph(inv), [], T0, inventory=inv, nas_slow_shared={"nas-emea"})
    nas = [p for p in probs if p.root == "shared/nas-emea"]
    assert len(nas) == 1
    assert sorted(nas[0].alerts) == ["a1", "a2"]
    others = [p for p in probs if p.root != "shared/nas-emea"]
    assert [p.alerts for p in others] == [["a3"]]


def test_ldap_rule_needs_two_apps_and_leaves_the_rest():
    inv = _inv()
    inv.shared["corp-ldap"] = SharedItem(id="corp-ldap", kind="ldap", name="LDAP", owner_group="iam", snow_ci="CI-L")
    inv.apps["jira"].shared.append("corp-ldap")
    probs = correlate([_alert("jira/url", "a1"), _alert("bitbucket/url", "a2")], DependencyGraph(inv), [], T0,
                      inventory=inv, ldap_slow_shared={"corp-ldap"})
    assert all(p.root != "shared/corp-ldap" for p in probs)  # only one app uses it
    assert sorted(a for p in probs for a in p.alerts) == ["a1", "a2"]


def test_shared_problem_lists_at_risk_apps_later_candidates_and_the_change():
    from sentinel.itsm.models import Change

    inv = _inv()
    inv.apps["jira"].shared.append("nas-emea")
    chg = Change("CHG1", "CI-NAS", "Filer update", "Closed", T0 - timedelta(hours=1), None, closed_at=T0 - timedelta(minutes=10))
    alerts = [_alert("shared/nas-emea", "a0"), _alert("jenkins/db", "a1", 2), _alert("bitbucket/url", "a2", 4)]
    (p,) = correlate(alerts, DependencyGraph(inv), [chg], T0, inventory=inv, nas_slow_shared={"nas-emea"})
    assert p.root == "shared/nas-emea" and p.layer == "storage"
    assert [c.component_id for c in p.candidates] == ["shared/nas-emea", "jenkins/db", "bitbucket/url"]
    assert p.candidates[1].reasons == ["started first"]
    assert p.affected_apps == ["app:bitbucket", "app:jenkins"]
    assert p.at_risk_apps == ["app:jira"]  # uses the NAS, no alert yet
    assert p.likely_change == "CHG1"


def test_alert_on_a_shared_item_is_not_an_app_and_sets_the_layer():
    inv = _inv()
    (p,) = correlate([_alert("shared/nas-emea", "a0")], DependencyGraph(inv), [], T0, inventory=inv,
                     dep_map=build_dependency_map(inv))
    assert p.root == "shared/nas-emea" and p.layer == "storage"
    assert p.affected_apps == []  # not "app:shared"


# --- 2. dependency map ----------------------------------------------------------------------

def test_map_has_servers_vips_nas_and_mounts():
    m = build_dependency_map(_inv())
    assert m.link("jenkins/db", host_node("db-01")).kind == "runs_on"
    assert m.link("group:jenkins/ctrl", host_node("jnk-01")).kind == "runs_on"
    assert m.link("jenkins/vip", avi_node("jenkins-vs")).kind == "fronted_by"
    # probe nas_paths on the controllers -> they mount the app's NAS share
    assert m.link(host_node("jnk-01"), "jenkins/nas").source == "probe"
    # mounted_by names the servers explicitly
    assert m.link(host_node("nx-01"), "nexus/nas").source == "yaml"
    # the same export path in two apps is one node ("FILL:" and trailing slash ignored)
    assert m.link("jenkins/nas", "nas:/vol/shared_ci") and m.link("nexus/nas", "nas:/vol/shared_ci")
    assert m.node_for("jenkins") == "app:jenkins"
    assert m.node_for("jenkins/ctrl") == "group:jenkins/ctrl"
    assert m.apps_using(host_node("db-01")) == {"jenkins", "nexus"}


def test_auto_shared_finds_host_and_export_used_by_two_apps():
    shared = build_dependency_map(_inv()).auto_shared()
    assert shared[host_node("db-01")] == ["jenkins", "nexus"]
    assert shared["nas:/vol/shared_ci"] == ["jenkins", "nexus"]
    assert host_node("nx-01") not in shared


def test_auto_shared_ignores_apps_that_only_depend_on_another_app():
    inv = _inv()
    inv.apps["jira"].depends_on_apps.append("nexus")
    shared = build_dependency_map(inv).auto_shared()
    assert host_node("nx-01") not in shared


def test_discovered_links_resolve_ips_and_drop_stale():
    inv = _inv()
    fresh = Link(avi_node("jenkins-vs"), host_node("10.0.0.3"), "routes_to", "avi", 1.0, T0)
    old = Link(avi_node("jenkins-vs"), host_node("old-01"), "routes_to", "avi", 1.0, T0 - timedelta(days=30))
    m = build_dependency_map(inv, [fresh, old], now=T0, max_age_days=7)
    assert m.link(avi_node("jenkins-vs"), host_node("jnk-03")) is not None
    assert m.nodes[host_node("jnk-03")].declared is False
    assert old in m.stale and host_node("old-01") not in m.nodes


# --- 3. correlation through the map ----------------------------------------------------------

def test_two_apps_on_one_server_form_one_problem_with_the_server_as_suspect():
    inv = _inv()
    m = build_dependency_map(inv)
    probs = correlate([_alert("jenkins", "a1"), _alert("nexus", "a2", 3)], DependencyGraph(inv), [], T0, inventory=inv, dep_map=m)
    assert len(probs) == 1
    p = probs[0]
    assert p.root in (host_node("db-01"), "nas:/vol/shared_ci")
    assert p.layer in ("host", "storage")
    assert "no alert of its own" in p.candidates[0].reasons[0]
    assert set(p.affected_apps) == {"app:jenkins", "app:nexus"}


def test_without_the_map_the_two_apps_stay_apart():
    inv = _inv()
    probs = correlate([_alert("jenkins", "a1"), _alert("nexus", "a2", 3)], DependencyGraph(inv), [], T0, inventory=inv)
    assert len(probs) == 2


def test_alerting_server_component_is_root_for_app_alert():
    inv = _inv()
    m = build_dependency_map(inv)
    probs = correlate([_alert("jenkins/db", "a1"), _alert("jenkins", "a2", 1)], DependencyGraph(inv), [], T0, inventory=inv, dep_map=m)
    assert len(probs) == 1 and probs[0].root == "jenkins/db"
    assert "app:nexus" in probs[0].at_risk_apps  # nexus runs on the same database server


def test_group_on_common_can_be_switched_off():
    inv = _inv()
    m = build_dependency_map(inv)
    cfg = CorrelationSettings(group_on_common=[])
    probs = correlate([_alert("jenkins", "a1"), _alert("nexus", "a2", 3)], DependencyGraph(inv), [], T0,
                      inventory=inv, dep_map=m, settings=cfg)
    assert len(probs) == 2


def test_weights_and_window_come_from_settings():
    inv = _inv()
    m = build_dependency_map(inv)
    cfg = CorrelationSettings(group_window_minutes=2)
    probs = correlate([_alert("jenkins", "a1"), _alert("nexus", "a2", 3)], DependencyGraph(inv), [], T0,
                      inventory=inv, dep_map=m, settings=cfg)
    assert len(probs) == 2  # 3 minutes apart, window is 2
    cfg = CorrelationSettings(weights={"started_first": 7.5}, confidence={"base": 0.3, "per_reason": 0.2})
    p = correlate([_alert("jira/url", "a1")], DependencyGraph(inv), [], T0, inventory=inv, settings=cfg)[0]
    assert p.candidates[0].score == 7.5
    assert p.confidence == pytest.approx(0.5)


# --- 4. correlation.yaml ---------------------------------------------------------------------

def test_correlation_yaml_loaded_and_bad_file_keeps_last_good(tmp_path):
    (tmp_path / "apps").mkdir()
    (tmp_path / "correlation.yaml").write_text("group_window_minutes: 20\nweights:\n  fan_out: 12\n", encoding="utf-8")
    store = InventoryStore(tmp_path)
    res = store.reload()
    assert not res.errors
    assert store.current.correlation.group_window_minutes == 20
    assert store.current.correlation.weights.fan_out == 12
    (tmp_path / "correlation.yaml").write_text("group_window_minutes: -1\nnot_a_setting: 1\n", encoding="utf-8")
    res = store.reload()
    assert any("correlation.yaml" in e.file for e in res.errors)
    assert store.current.correlation.group_window_minutes == 20
    (tmp_path / "correlation.yaml").unlink()
    store.reload()
    assert store.current.correlation.group_window_minutes == 15


def test_example_correlation_yaml_is_valid():
    from pathlib import Path

    from sentinel.correlate.settings import load_correlation_file

    cfg = load_correlation_file(Path(__file__).parents[3] / "fixtures/inventory-example" / "correlation.yaml")
    assert cfg == CorrelationSettings()  # the example documents the defaults


def test_mounted_by_must_name_an_item_of_the_app(tmp_path):
    from tests.inventory.conftest import write_app

    write_app(tmp_path, "jenkins", extra_components=[
        {"id": "nas", "kind": "nas_share", "name": "NAS", "owner_group": "s", "hosts": ["/vol/x"], "mounted_by": ["nope"]},
    ])
    res = InventoryStore(tmp_path).reload()
    assert any("mounted_by" in e.message for e in res.errors)


# --- 5. Avi pool discovery -----------------------------------------------------------------

def test_avi_pool_members_read_from_pool_objects():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/login":
            return httpx.Response(200, json={})
        if req.url.path == "/api/virtualservice-inventory":
            return httpx.Response(200, json={"results": [
                {"name": "jenkins-vs", "pools": [{"url": "https://ctrl/api/pool/pool-1#p1"}, {"uuid": "pool-2"}]},
                {"name": "other-vs", "pools": [{"uuid": "pool-9"}]},
            ]})
        if req.url.path == "/api/pool/pool-1":
            return httpx.Response(200, json={"servers": [{"hostname": "jnk-01", "ip": {"addr": "10.0.0.1"}}, {"ip": {"addr": "10.0.0.3"}}]})
        if req.url.path == "/api/pool/pool-2":
            return httpx.Response(200, json={"servers": [{"hostname": "jnk-01"}]})
        return httpx.Response(404)

    ctrl = AviController("https://ctrl", "u", "p", http=httpx.Client(transport=httpx.MockTransport(handler)))
    comp = Component(id="vip", kind="avi_vs", name="VIP", owner_group="net", hosts=["jenkins-vs"])
    assert discover_pool_members(comp, ctrl) == {"jenkins-vs": ["jnk-01", "10.0.0.3"]}


# --- 6. drift report -----------------------------------------------------------------------

def test_drift_lists_unknown_members_other_app_agents_and_auto_shared():
    inv = _inv()
    links = [
        Link(avi_node("jenkins-vs"), host_node("rogue-01"), "routes_to", "avi", 1.0, T0),
        Link(avi_node("jenkins-vs"), host_node("nx-01"), "routes_to", "avi", 1.0, T0),
        Link(avi_node("jenkins-vs"), host_node("jnk-01"), "routes_to", "avi", 1.0, T0),
    ]
    m = build_dependency_map(inv, links, now=T0)
    agents = [
        SimpleNamespace(host="stray-01", app=None, state="unknown_host"),
        SimpleNamespace(host="jnk-02", app="jenkins", state="silent"),
    ]
    kinds = {(f.kind, f.item) for f in compute_drift(inv, m, agents)}
    assert ("avi_member_not_in_inventory", "rogue-01") in kinds
    assert ("avi_member_other_app", "nx-01") in kinds
    assert ("agent_unknown_host", "stray-01") in kinds
    assert ("agent_silent", "jnk-02") in kinds
    assert ("auto_shared", "db-01") in kinds
    assert not any(k == "avi_member_not_in_inventory" and i == "jnk-01" for k, i in kinds)


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_map_and_drift_api(tmp_path):
    from pathlib import Path

    from sqlalchemy.orm import Session

    from sentinel.inventory.links import record_links
    from tests.conftest import copy_example_hosts

    example = Path(__file__).parents[3] / "fixtures/inventory-example"
    (tmp_path / "apps").mkdir()
    for name in ("jenkins", "bitbucket"):
        (tmp_path / "apps" / f"{name}.yaml").write_text((example / "apps" / f"{name}.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "shared.yaml").write_text((example / "shared.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    copy_example_hosts(tmp_path / "apps")
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'db.sqlite'}")
    app = create_app(settings, directory=_FakeDir())
    with TestClient(app) as c:
        with Session(app.state.engine) as s:
            record_links(s, [Link(avi_node("FILL-bitbucket-vs"), host_node("rogue-99"), "routes_to", "avi")], datetime.now(timezone.utc))
            s.commit()
        c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})
        r = c.get("/api/inventory/map")
        assert r.status_code == 200
        body = r.json()
        assert any(n["id"] == "app:bitbucket" for n in body["nodes"])
        assert any(ln["kind"] == "runs_on" for ln in body["links"])
        d = c.get("/api/inventory/drift")
        assert d.status_code == 200
        dj = d.json()
        assert dj["discovery"]["avi_links"] == 1
        assert any(f["kind"] == "avi_member_not_in_inventory" and f["item"] == "rogue-99" for f in dj["findings"])
