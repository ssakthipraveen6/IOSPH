"""Golden path as an ordered list (inventory/golden-path.yaml)."""

import shutil
from pathlib import Path

from sentinel.api.golden_path import golden_path_payload
from sentinel.envscope import filter_inventory
from sentinel.inventory.loader import InventoryStore

ROOT = Path(__file__).parents[3]


def _copy_demo(tmp_path: Path) -> Path:
    d = tmp_path / "inv"
    shutil.copytree(ROOT / "fixtures/inventory-demo", d)
    return d


def test_demo_path_keeps_its_order(tmp_path):
    d = _copy_demo(tmp_path)
    res = InventoryStore(d, default_env="stg_demo").reload()
    assert not [e for e in res.errors if "golden" in e.file]
    paths = res.inventory.golden_paths
    assert [p.id for p in paths] == ["delivery"]
    assert paths[0].steps == ["demo-bitbucket", "demo-jenkins", "demo-sonarqube", "demo-artifactory"]
    payload = golden_path_payload(res.inventory, {})
    assert payload["configured"] is True
    assert [s["app"] for s in payload["paths"][0]["steps"]] == paths[0].steps
    assert payload["paths"][0]["steps"][0]["name"] == "Demo Bitbucket"


def test_no_file_means_not_configured():
    inv = InventoryStore(ROOT / "fixtures/inventory-example").reload().inventory
    assert inv.golden_paths == []
    assert golden_path_payload(inv, {}) == {"configured": False, "paths": []}


def test_unknown_app_is_reported_and_left_out(tmp_path):
    d = _copy_demo(tmp_path)
    (d / "golden-path.yaml").write_text(
        "paths:\n"
        "  - {id: good, name: Good, steps: [demo-bitbucket, demo-jenkins]}\n"
        "  - {id: bad, name: Bad, steps: [demo-bitbucket, no-such-app]}\n",
        encoding="utf-8",
    )
    res = InventoryStore(d, default_env="stg_demo").reload()
    assert [p.id for p in res.inventory.golden_paths] == ["good"]
    assert any("no-such-app" in e.message for e in res.errors)


def test_bad_file_keeps_last_good_paths(tmp_path):
    d = _copy_demo(tmp_path)
    store = InventoryStore(d, default_env="stg_demo")
    store.reload()
    (d / "golden-path.yaml").write_text("paths:\n  - {id: x, name: X, steps: [demo-jenkins]}\n", encoding="utf-8")  # one step
    res = store.reload()
    assert any("golden-path.yaml" in e.file for e in res.errors)
    assert [p.id for p in res.inventory.golden_paths] == ["delivery"]


def test_environment_view_keeps_paths_whose_apps_are_all_there(tmp_path):
    d = _copy_demo(tmp_path)
    inv = InventoryStore(d, default_env="stg_demo").reload().inventory
    assert [p.id for p in filter_inventory(inv, "stg_demo", "stg_demo").golden_paths] == ["delivery"]
    assert filter_inventory(inv, "prod", "stg_demo").golden_paths == []
