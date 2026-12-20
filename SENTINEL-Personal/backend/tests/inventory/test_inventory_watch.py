"""The API picks up inventory edits by itself, like the worker (go-live fixes, step 7).

Before: after a YAML edit the API kept the old inventory until someone pressed
Inventory -> Reload or restarted it, while the worker already used the new one.
"""
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.inventory.watch import InventoryWatcher
from sentinel.main import create_app

ROOT = Path(__file__).parents[3]


def _copy(tmp_path: Path) -> Path:
    inv = tmp_path / "inventory"
    shutil.copytree(ROOT / "fixtures" / "inventory-example", inv)
    return inv


def _rename_app(inv: Path, app: str, new_name: str) -> None:
    p = inv / "apps" / f"{app}.yaml"
    lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
    idx = next(i for i, line in enumerate(lines) if line.startswith("name: "))
    lines[idx] = f"name: {new_name}\n"
    p.write_text("".join(lines), encoding="utf-8")


def test_store_reloads_only_when_an_inventory_file_changed(tmp_path):
    inv = _copy(tmp_path)
    store = InventoryStore(inv)
    store.reload()
    assert store.reload_if_changed() is None
    _rename_app(inv, "sonarqube", "SonarQube (renamed in YAML)")
    result = store.reload_if_changed()
    assert result is not None and result.errors == []
    assert store.everything.apps["sonarqube"].name == "SonarQube (renamed in YAML)"
    assert store.reload_if_changed() is None
    (inv / "hosts" / "sonarqube.ini").write_text("[linux]\nsq-new-01\n", encoding="utf-8")
    assert store.reload_if_changed() is not None


def test_api_sees_a_yaml_edit_without_the_reload_button(tmp_path):
    inv = _copy(tmp_path)
    app = create_app(Settings(environment="staging", inventory_dir=inv, database_url="sqlite:///:memory:"))
    with TestClient(app):
        watcher = app.state.inventory_watcher
        assert isinstance(watcher, InventoryWatcher) and watcher._thread is not None
        assert watcher.check() is False
        _rename_app(inv, "sonarqube", "SonarQube (renamed in YAML)")
        assert watcher.check() is True
        assert app.state.inventory_store.everything.apps["sonarqube"].name == "SonarQube (renamed in YAML)"
        # A broken edit keeps the last good app and shows the error on the Inventory page.
        (inv / "apps" / "sonarqube.yaml").write_text("app: sonarqube\nname: [broken\n", encoding="utf-8")
        assert watcher.check() is True
        assert app.state.inventory_store.everything.apps["sonarqube"].name == "SonarQube (renamed in YAML)"
        assert [e for e in app.state.inventory_errors if e.file.endswith("sonarqube.yaml")]
    assert watcher._thread is None


def test_a_failing_check_never_breaks_the_api(tmp_path):
    class Broken:
        def reload_if_changed(self):
            raise OSError("share went away")

    seen = []
    w = InventoryWatcher(Broken(), on_reload=seen.append, interval_s=3600)
    assert w.check() is False and seen == []
    w.start()
    w.stop()
    assert w._thread is None
