from pathlib import Path

from sentinel.inventory.loader import InventoryStore

ROOT = Path(__file__).parents[3]


def test_demo_inventory_loads_cleanly_and_has_all_kinds():
    demo_dir = ROOT / "fixtures/inventory-demo"
    res = InventoryStore(demo_dir, default_env="stg_demo").reload()
    assert res.errors == []
    inv = res.inventory
    assert len(inv.apps) == 10
    assert len(inv.host_ip) >= 115
    assert all(ip.startswith("198.51.100.") for ip in inv.host_ip.values())
    kinds = {c.kind for c in inv.components.values()}
    assert {"server", "database", "avi_vs", "url", "nas_share", "k8s_cluster", "custom_check"} <= kinds
    assert all(app.env == "stg_demo" for app in inv.apps.values())
    assert all(item.env == "stg_demo" for item in inv.shared.values())


def test_duplicate_app_across_extra_dirs_is_an_error(tmp_path):
    (tmp_path / "d1" / "apps").mkdir(parents=True)
    (tmp_path / "d2" / "apps").mkdir(parents=True)
    yaml_txt = "schema: 2\napp: dup\nname: Dup\nowner_group: ops\nsnow_ci: CI-1\n"
    (tmp_path / "d1" / "apps" / "dup.yaml").write_text(yaml_txt, encoding="utf-8")
    (tmp_path / "d2" / "apps" / "dup.yaml").write_text(yaml_txt, encoding="utf-8")

    res = InventoryStore(tmp_path / "d1", extra_dirs=[tmp_path / "d2"]).reload()
    assert any("duplicate app id 'dup'" in e.message for e in res.errors)
