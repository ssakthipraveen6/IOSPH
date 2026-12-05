from tests.inventory.conftest import write_app
from sentinel.inventory.loader import InventoryStore


def test_unknown_dependency_rejects_file_and_keeps_last_good(tmp_path):
    write_app(tmp_path, "jenkins", deps={"controller-1": ["jenkins/db"], "db": []})
    store = InventoryStore(tmp_path)
    assert store.reload().errors == []
    write_app(tmp_path, "jenkins", deps={"controller-1": ["jenkins/nope"], "db": []})
    result = store.reload()
    assert result.errors[0].file.endswith("jenkins.yaml")
    assert "jenkins/nope" in result.errors[0].message
    assert "jenkins/db" in store.current.components["jenkins/controller-1"].depends_on


def test_cycle_rejected(tmp_path):
    write_app(tmp_path, "a1", deps={"c1": ["a1/c2"], "c2": ["a1/c1"]})
    result = InventoryStore(tmp_path).reload()
    assert "cycle" in result.errors[0].message.lower()


def test_duplicate_component_id_rejected(tmp_path):
    write_app(
        tmp_path,
        "a1",
        extra_components=[
            {"id": "db", "kind": "database", "name": "db1", "owner_group": "dba"},
            {"id": "db", "kind": "database", "name": "db2", "owner_group": "dba"},
        ],
    )
    result = InventoryStore(tmp_path).reload()
    assert len(result.errors) == 1
    assert "db" in result.errors[0].message


def test_invalid_yaml_syntax_reported(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    (apps_dir / "broken.yaml").write_text("app: [", encoding="utf-8")
    result = InventoryStore(tmp_path).reload()
    assert len(result.errors) == 1
    assert result.errors[0].file.endswith("broken.yaml")
