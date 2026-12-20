from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from sentinel.inventory.appmap import build_app_map, build_estate_graph
from sentinel.inventory.depmap import Link, build_dependency_map
from sentinel.inventory.loader import InventoryStore


def test_appmap_layers_collapse_stale_and_size():
    inv_dir = Path(__file__).parents[3] / "fixtures" / "inventory-example"
    store = InventoryStore(inv_dir)
    store.reload()
    inv = store.everything
    dep_map = build_dependency_map(inv)
    now = datetime.now(timezone.utc)

    # Inject a stale discovered link on jenkins
    dep_map.links.append(
        Link(
            src="app:jenkins",
            dst="shared/nas-emea",
            kind="discovered_mount",
            source="probe",
            confidence=0.8,
            last_seen=now - timedelta(days=30),
        )
    )

    m = build_app_map(inv, dep_map, "jenkins", {}, now)
    assert m["app"] == "jenkins"
    assert m["layers"] == ["edge", "component", "hosts", "data", "shared"]

    # Large host groups (> 6) collapse by default
    win_group = next(n for n in m["nodes"] if n["id"] == "group:jenkins/win-build")
    assert win_group["collapsed"] is True
    assert win_group["counts"]["count"] > 6

    # depends_on_apps: jenkins -> artifactory
    assert any(n["id"] == "app:artifactory" for n in m["nodes"])
    assert any(lk["src"] == "app:jenkins" and lk["dst"] == "app:artifactory" for lk in m["links"])

    # Stale link marked stale=True
    assert any(lk["kind"] == "discovered_mount" and lk["stale"] is True for lk in m["links"])

    # Payload size under 200 KB
    assert len(json.dumps(m).encode("utf-8")) < 200 * 1024

    # Expanding win-build reveals its hosts
    expanded = build_app_map(inv, dep_map, "jenkins", {}, now, expand="group:jenkins/win-build")
    win_exp = next(n for n in expanded["nodes"] if n["id"] == "group:jenkins/win-build")
    assert win_exp["collapsed"] is False
    assert any(n["kind"] == "host" for n in expanded["nodes"])


def test_estate_graph_has_no_hosts():
    inv_dir = Path(__file__).parents[3] / "fixtures" / "inventory-example"
    store = InventoryStore(inv_dir)
    store.reload()
    inv = store.everything
    dep_map = build_dependency_map(inv)
    g = build_estate_graph(inv, dep_map, {}, [])
    assert len(g["apps"]) > 0
    assert len(g["shared"]) > 0
    assert all(n["id"].startswith("app:") for n in g["apps"])
    # B4 (T4.1): empty states -> shared items default to no_data, never healthy
    assert all(s["status"] == "no_data" for s in g["shared"])


def test_b4_shared_status_and_b8_group_counts_and_b9_shared_apps():
    from types import SimpleNamespace
    inv_dir = Path(__file__).parents[3] / "fixtures" / "inventory-example"
    store = InventoryStore(inv_dir)
    store.reload()
    inv = store.everything
    dep_map = build_dependency_map(inv)
    now = datetime.now(timezone.utc)

    # T4.2 & T4.3: open problem root -> critical; healthy state -> healthy
    prob = SimpleNamespace(id="p1", root="shared/nas-emea", affected_apps=["jenkins"], at_risk_apps=[])
    states = {"shared/pg-core": SimpleNamespace(status="healthy")}
    g = build_estate_graph(inv, dep_map, states, [prob])
    by_sh = {s["id"]: s for s in g["shared"]}
    assert by_sh["shared/nas-emea"]["status"] == "critical"
    assert by_sh["shared/pg-core"]["status"] == "healthy"
    assert by_sh["shared/avi-emea"]["status"] == "no_data"

    # T8.3: app with open problem as root shows critical even with empty component states
    prob_app = SimpleNamespace(id="p2", root="artifactory/nas", affected_apps=["artifactory"], at_risk_apps=[])
    g2 = build_estate_graph(inv, dep_map, {}, [prob_app])
    art_node = next(a for a in g2["apps"] if a["app"] == "artifactory")
    assert art_node["status"] == "critical"

    # T9.1 & T9.2: app-level shared: [...] (e.g. argocd -> corp-sso) is counted
    assert by_sh["shared/corp-sso"]["app_count"] >= 1
    assert "argocd" in by_sh["shared/corp-sso"]["apps_using"]
    expected_avi = sum(1 for a in inv.apps.values() if a.enabled and "avi-emea" in (a.shared or []))
    assert by_sh["shared/avi-emea"]["app_count"] >= expected_avi

    # T8.2: group counts from host states
    win_group_cfg = next(g for g in inv.apps["jenkins"].node_groups if g.id == "win-build")
    hnames = [h.strip().lower() for h in win_group_cfg.hosts[:4]]
    host_states = {
        f"host:{hnames[0]}": SimpleNamespace(status="healthy"),
        f"host:{hnames[1]}": SimpleNamespace(status="healthy"),
        f"host:{hnames[2]}": SimpleNamespace(status="healthy"),
        f"host:{hnames[3]}": SimpleNamespace(status="critical"),
    }
    m = build_app_map(inv, dep_map, "jenkins", host_states, now)
    win = next(n for n in m["nodes"] if n["id"] == "group:jenkins/win-build")
    assert win["counts"]["ok"] == 3
    assert win["counts"]["crit"] == 1
    assert win["counts"]["no_data"] == win["counts"]["count"] - 4


def test_b6_collapsed_group_preserves_links_and_b7_noise_cap():
    inv_dir = Path(__file__).parents[3] / "fixtures" / "inventory-example"
    store = InventoryStore(inv_dir)
    store.reload()
    inv = store.everything
    dep_map = build_dependency_map(inv)
    now = datetime.now(timezone.utc)

    # B6 (T6.1): 10 hosts in win-build mounting nas-emea -> collapsed has group->nas link with via_hosts=10
    win_group_cfg = next(g for g in inv.apps["jenkins"].node_groups if g.id == "win-build")
    for h in win_group_cfg.hosts[:10]:
        dep_map.links.append(Link(src=f"host:{h.strip().lower()}", dst="shared/nas-emea", kind="mounts", source="probe"))

    m = build_app_map(inv, dep_map, "jenkins", {}, now)
    node_ids = {n["id"] for n in m["nodes"]}
    # T6.3: no link references a hidden host
    for lk in m["links"]:
        assert lk["src"] in node_ids and lk["dst"] in node_ids

    grp_links = [lk for lk in m["links"] if lk["src"] == "group:jenkins/win-build" and lk["dst"] == "shared/nas-emea"]
    assert len(grp_links) == 1
    assert grp_links[0]["via_hosts"] == 10

    # T6.2: expanded group restores host links and removes merged group link
    m_exp = build_app_map(inv, dep_map, "jenkins", {}, now, expand="group:jenkins/win-build")
    assert not any(lk["src"] == "group:jenkins/win-build" and lk["dst"] == "shared/nas-emea" for lk in m_exp["links"])
    assert sum(1 for lk in m_exp["links"] if lk["src"].startswith("host:") and lk["dst"] == "shared/nas-emea") == 10

    # B7 (T7.1, T7.3, T7.4): only artifactory added as other app; avi-emea has other_apps=16; < 15KB & < 40 nodes in PROD
    from sentinel.envscope import filter_inventory
    prod_inv = filter_inventory(inv, "prod", "prod")
    prod_map = build_app_map(prod_inv, build_dependency_map(prod_inv), "jenkins", {}, now)
    other_apps = [n for n in m["nodes"] if n["kind"] == "app" and n["id"] != "app:jenkins"]
    assert [n["id"] for n in other_apps] == ["app:artifactory"]
    avi_node = next(n for n in m["nodes"] if n["id"] == "shared/avi-emea")
    assert avi_node["other_apps"] == 16
    assert len(prod_map["nodes"]) < 40
    assert len(json.dumps(prod_map).encode("utf-8")) < 15 * 1024

    # T7.3: ?expand=shared/avi-emea adds up to 8 apps and sets hidden_count
    m_avi = build_app_map(inv, dep_map, "jenkins", {}, now, expand="shared/avi-emea")
    avi_exp = next(n for n in m_avi["nodes"] if n["id"] == "shared/avi-emea")
    assert avi_exp["hidden_count"] == 8
    assert len([n for n in m_avi["nodes"] if n["kind"] == "app" and n["id"] != "app:jenkins"]) <= 9
