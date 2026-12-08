from pathlib import Path
import pytest
import yaml

from sentinel.inventory.loader import Inventory, InventoryStore


def write_app(root: Path, app_id: str, deps: dict[str, list[str]] | None = None, extra_components: list[dict] | None = None) -> Path:
    apps_dir = root / "apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    deps = deps or {}
    comp_ids = set(deps.keys())

    components = []
    for cid in sorted(comp_ids):
        components.append(
            {
                "id": cid,
                "kind": "server",
                "name": cid,
                "owner_group": "devops",
                "depends_on": deps.get(cid, []),
            }
        )
    if extra_components:
        components.extend(extra_components)

    data = {
        "app": app_id,
        "name": app_id.title(),
        "owner_group": "devops",
        "snow_ci": f"CI-{app_id.upper()}",
        "components": components,
    }
    p = apps_dir / f"{app_id}.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


@pytest.fixture
def example_inventory(tmp_path) -> Inventory:
    example_dir = Path(__file__).parents[3] / "fixtures/inventory-example"
    (tmp_path / "shared.yaml").write_text((example_dir / "shared.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    (apps_dir / "jenkins.yaml").write_text((example_dir / "apps/jenkins.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "hosts").mkdir(exist_ok=True)
    (tmp_path / "hosts/jenkins.ini").write_text((example_dir / "hosts/jenkins.ini").read_text(encoding="utf-8"), encoding="utf-8")
    store = InventoryStore(tmp_path)
    res = store.reload()
    assert res.errors == []
    return store.current


@pytest.fixture
def example_two_apps(tmp_path) -> Inventory:
    write_app(tmp_path, "artifactory", deps={"vip": []})
    write_app(tmp_path, "jenkins", deps={"controller-1": ["artifactory/vip"]})
    store = InventoryStore(tmp_path)
    res = store.reload()
    assert res.errors == []
    return store.current
