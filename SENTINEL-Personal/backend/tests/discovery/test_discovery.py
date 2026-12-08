"""Plan 14 part B: dependencies SENTINEL discovers itself."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import select

from sentinel.alerts.engine import Alert
from sentinel.collect.pollers.avi import vs_addresses
from sentinel.collect.pollers.k8s_volumes import match_export, nfs_volumes, volume_links
from sentinel.config import Settings
from sentinel.correlate.engine import correlate
from sentinel.inventory.connections import connection_links, parse_rows
from sentinel.inventory.depmap import Link, build_dependency_map, host_node, k8s_node, nas_node
from sentinel.inventory.drift import compute_drift
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.links import DiscoveredLinkRow
from sentinel.inventory.loader import Inventory, InventoryStore
from sentinel.inventory.models import AppFile, Component
from sentinel.inventory.shared import SharedItem
from sentinel.main import create_app


ROOT = Path(__file__).parents[3]
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def _inv() -> Inventory:
    shared = {"nas-emea": SharedItem(id="nas-emea", kind="nas_filer", name="NAS EMEA", owner_group="storage", snow_ci="CI-NAS")}
    apps = {
        "jenkins": AppFile(app="jenkins", name="Jenkins", owner_group="dev", snow_ci="CI-J", components=[
            Component(id="ctl", kind="server", name="Controller", owner_group="dev", hosts=["jnk-01", "jnk-02"]),
            Component(id="k8s", kind="k8s_cluster", name="Build", owner_group="plat", namespaces=["ci-jenkins"],
                      cluster_name="build-1", api_url="https://k8s.corp:6443", secret="k8s-token"),
        ]),
        "artifactory": AppFile(app="artifactory", name="Artifactory", owner_group="dev", snow_ci="CI-A", components=[
            Component(id="app", kind="server", name="App", owner_group="dev", hosts=["art-01"]),
            Component(id="vip", kind="avi_vs", name="VIP", owner_group="net", hosts=["art-vs"]),
            Component(id="nas", kind="nas_share", name="Filestore", owner_group="storage", hosts=["/vol/art"],
                      depends_on=["shared/nas-emea"]),
        ]),
    }
    comps = {f"{a}/{c.id}": c for a, app in apps.items() for c in app.components}
    return Inventory(apps=apps, components=comps, shared=shared,
                     host_ip={"jnk-01": "10.0.0.1", "jnk-02": "10.0.0.2", "art-01": "10.0.0.10"})


# --- B1 connections ---------------------------------------------------------------------

def test_rows_are_validated_and_peers_mapped_to_hosts_vips_or_ips():
    rows = parse_rows([
        {"peer": "10.0.0.10", "port": 8081, "direction": "client", "count": 4},
        {"peer": "10.0.0.99", "port": 443, "direction": "client", "count": 1},
        {"peer": "10.0.0.50", "port": 443, "direction": "client", "count": 2},
        {"peer": "10.0.0.2", "port": 8080, "direction": "server", "count": 1},
        {"peer": "not-an-ip", "port": 1, "direction": "client"},
        {"peer": "10.0.0.3", "port": 0, "direction": "client"},
        {"peer": "10.0.0.3", "port": 80, "direction": "sideways"},
    ])
    assert len(rows) == 4
    links = {(ln.src, ln.dst) for ln, _ in connection_links("jnk-01", rows, _inv(), {"10.0.0.50": "avi:art-vs"}, NOW)}
    assert ("host:jnk-01", "host:art-01") in links
    assert ("host:jnk-01", "ip:10.0.0.99") in links
    assert ("host:jnk-01", "avi:art-vs") in links
    assert ("host:jnk-02", "host:jnk-01") in links  # jnk-02 connected to us


def test_connects_to_is_a_dependency_and_has_address_is_not():
    inv = _inv()
    found = [
        Link("host:jnk-01", "host:art-01", "connects_to", "probe", 0.9, NOW),
        Link("avi:art-vs", "ip:10.0.0.50", "has_address", "avi", 1.0, NOW),
    ]
    m = build_dependency_map(inv, found, now=NOW)
    assert "host:art-01" in m.needs("jenkins/ctl")
    assert "jenkins" in m.apps_using("host:art-01")
    assert "ip:10.0.0.50" not in m.nodes


def test_drift_reports_undeclared_dependency_and_unknown_peer():
    inv = _inv()
    found = [
        Link("host:jnk-01", "host:art-01", "connects_to", "probe", 0.9, NOW),
        Link("host:jnk-01", "ip:10.9.9.9", "connects_to", "probe", 0.9, NOW),
        Link("host:jnk-02", "ip:10.9.9.9", "connects_to", "probe", 0.9, NOW),
    ]
    kinds = {f.kind: f for f in compute_drift(inv, build_dependency_map(inv, found, now=NOW))}
    assert kinds["undeclared_dependency"].item == "jenkins -> artifactory"
    assert kinds["unknown_peer"].item == "10.9.9.9" and kinds["unknown_peer"].apps == ["jenkins"]
    inv.apps["jenkins"].depends_on_apps.append("artifactory")
    kinds = {f.kind for f in compute_drift(inv, build_dependency_map(inv, found, now=NOW))}
    assert "undeclared_dependency" not in kinds


def test_two_apps_talking_to_one_server_are_correlated_through_it():
    inv = _inv()
    inv.apps["artifactory"].components.append(Component(id="db", kind="database", name="DB", owner_group="dba", hosts=["db-01"]))
    inv.components["artifactory/db"] = inv.apps["artifactory"].components[-1]
    found = [Link("host:jnk-01", "host:db-01", "connects_to", "probe", 0.9, NOW)]
    m = build_dependency_map(inv, found, now=NOW)
    alerts = [Alert("a1", "r", "jenkins/ctl", NOW, None, "critical"), Alert("a2", "r", "artifactory/app", NOW + timedelta(minutes=1), None, "critical")]
    inv.apps["artifactory"].components[0].depends_on.append("artifactory/db")
    m = build_dependency_map(inv, found, now=NOW)
    probs = correlate(alerts, DependencyGraph(inv), [], NOW, inventory=inv, dep_map=m)
    assert len(probs) == 1 and probs[0].root == "host:db-01"


def test_ingest_endpoint(tmp_path, monkeypatch):
    from tests.correlate.test_dependency_map import _FakeDir

    monkeypatch.setenv("SENTINEL_INGEST_TOKEN", "tok")
    settings = Settings(environment="staging", inventory_dir=ROOT / "fixtures/inventory-demo", database_url=f"sqlite:///{tmp_path / 'c.db'}",
                        ingest_tokens=["SENTINEL_INGEST_TOKEN"], ui_dist_dir=tmp_path / "x", api_metrics_push=False, _env_file=None)
    app = create_app(settings, directory=_FakeDir())
    c = TestClient(app)
    body = {"host": "demo-jnk-ctl-01", "connections": [{"peer": "198.51.100.61", "port": 8081, "direction": "client", "count": 3}]}
    assert c.post("/api/ingest/connections", json=body, headers={"Authorization": "Bearer bad"}).status_code == 403
    assert c.post("/api/ingest/connections", json={"host": "x"}, headers={"Authorization": "Bearer tok"}).status_code == 422
    big = {"host": "h", "connections": [{"peer": "10.0.0.1", "port": 1, "direction": "client", "count": 1}] * 9000}
    assert c.post("/api/ingest/connections", json=big, headers={"Authorization": "Bearer tok"}).status_code == 413
    r = c.post("/api/ingest/connections", json=body, headers={"Authorization": "Bearer tok"})
    assert r.status_code == 200 and r.json()["links"] == 1
    with app.state.session_factory() as s:
        row = s.scalars(select(DiscoveredLinkRow)).one()
    assert (row.src, row.dst, row.kind, row.source) == ("host:demo-jnk-ctl-01", "host:demo-art-app-01", "connects_to", "probe")
    assert row.detail == {"port": 8081, "count": 3}


# --- B2/B3 Kubernetes volumes and mount events --------------------------------------------

PVS = {"items": [
    {"spec": {"claimRef": {"namespace": "ci-jenkins", "name": "ws"}, "nfs": {"server": "filer1", "path": "/vol/art/pvc-1"}}},
    {"spec": {"claimRef": {"namespace": "ci-jenkins", "name": "cache"},
              "csi": {"driver": "nfs.csi.k8s.io", "volumeAttributes": {"server": "filer1", "share": "/vol/other", "subdir": "x"}}}},
    {"spec": {"claimRef": {"namespace": "kube-system"}, "csi": {"driver": "ebs.csi.aws.com"}}},
    {"spec": {"nfs": {"server": "f", "path": "/unclaimed"}}},
]}


def test_nfs_volumes_and_export_matching():
    vols = nfs_volumes(PVS)
    assert [(v.namespace, v.path) for v in vols] == [("ci-jenkins", "/vol/art/pvc-1"), ("ci-jenkins", "/vol/other/x")]
    assert match_export("/vol/art/pvc-1", ["/vol", "/vol/art/", "/vol/artifacts"]) == "/vol/art"
    assert match_export("/vol/artifacts2", ["/vol/artifacts"]) is None
    links = volume_links("build-1", vols, ["/vol/art"], NOW)
    assert {(ln.src, ln.dst) for ln in links} == {
        (k8s_node("build-1", "ci-jenkins"), nas_node("/vol/art")),
        (k8s_node("build-1", "ci-jenkins"), "nas:filer1:/vol/other/x"),
    }


def test_failed_mount_event_becomes_a_shared_nas_problem():
    from sentinel.jobs.correlate_jobs import _k8s_mount_events

    inv = _inv()
    m = build_dependency_map(inv, volume_links("build-1", nfs_volumes(PVS), ["/vol/art"], NOW), now=NOW)
    assert k8s_node("build-1", "ci-jenkins") in m.needs("jenkins/k8s")
    assert "jenkins" in m.apps_using(nas_node("/vol/art"))

    class Logs:
        def search(self, q):
            if q.text != "FailedMount":
                return []
            return [SimpleNamespace(at=NOW, attributes={"reason": "FailedMount", "namespace": "ci-jenkins"}, message="mount failed")]

    ctx = SimpleNamespace(log_store=Logs(), now=NOW)
    events = _k8s_mount_events(ctx, inv, m, NOW - timedelta(minutes=15))
    assert events and events[0]["nas_shared"] == "nas-emea"
    alerts = [Alert("a1", "r", "jenkins/k8s", NOW, None, "critical")]
    probs = correlate(alerts, DependencyGraph(inv), [], NOW, inventory=inv, k8s_events=events, dep_map=m)
    assert probs[0].root == "shared/nas-emea" and probs[0].layer == "storage"


# --- B4 / C1 Avi addresses and the VIP vs localhost feed ------------------------------------

def test_vs_addresses_flat_and_config_shapes():
    assert vs_addresses({"vip": [{"ip_address": {"addr": "10.1.1.1"}, "floating_ip": {"addr": "10.1.1.2"}}]}) == ["10.1.1.1", "10.1.1.2"]
    assert vs_addresses({"config": {"vip": [{"ip_address": {"addr": "10.1.1.3"}}]}}) == ["10.1.1.3"]
    assert vs_addresses({}) == []


def test_vip_local_stats_uses_pool_members():
    from sentinel.jobs import correlate_jobs
    from sentinel.stores.metrics import Sample

    correlate_jobs._BASELINE_CACHE.clear()
    inv = _inv()
    m = build_dependency_map(inv, [Link("avi:art-vs", "host:art-01", "routes_to", "avi", 1.0, NOW)], now=NOW)

    class M:
        def instant(self, q):
            if "avi_vs_response_ms[15m]" in q:
                return [Sample({"sentinel_component": "artifactory/vip"}, 900.0, NOW)]
            if "avi_vs_response_ms[7d]" in q:
                return [Sample({"sentinel_component": "artifactory/vip"}, 200.0, NOW)]
            if "localhost_ms[15m]" in q:
                return [Sample({"host": "art-01"}, 21.0, NOW), Sample({"host": "jnk-01"}, 999.0, NOW)]
            return [Sample({"host": "art-01"}, 20.0, NOW)]

    stats = correlate_jobs._vip_local_stats(SimpleNamespace(metrics=M(), now=NOW), inv, m)
    assert stats == {"artifactory/vip": {"vip_p95_ms": 900.0, "vip_baseline_ms": 200.0, "local_p95_ms": 21.0, "local_baseline_ms": 20.0}}
