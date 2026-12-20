"""The gateway asks only for passwords of databases it really reads (go-live fixes, step 2).

A database switched off in YAML (or its whole app) has no receiver in gateway.yaml. In prod
the launcher stops when a wanted secret is missing, so asking for those would stop the
gateway while apps are switched on one at a time.
"""
import shutil
from pathlib import Path

from sentinel.collect.gateway_config import render_gateway_config
from sentinel.collect.gateway_env import db_env_key, gateway_secret_map
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore

ROOT = Path(__file__).parents[3]


def _store(tmp_path: Path, edit) -> InventoryStore:
    inv = tmp_path / "inventory"
    shutil.copytree(ROOT / "fixtures" / "inventory-example", inv)
    edit(inv)
    store = InventoryStore(inv)
    assert store.reload().errors == []
    return store


def _switch_off_app(inv: Path, app: str) -> None:
    p = inv / "apps" / f"{app}.yaml"
    text = p.read_text(encoding="utf-8")
    assert "\nenabled: true\n" in text
    p.write_text(text.replace("\nenabled: true\n", "\nenabled: false\n", 1), encoding="utf-8")


def _switch_off_component(inv: Path, app: str, comp: str) -> None:
    p = inv / "apps" / f"{app}.yaml"
    text = p.read_text(encoding="utf-8")
    marker = f"  - id: {comp}\n"
    assert marker in text
    p.write_text(text.replace(marker, marker + "    enabled: false\n", 1), encoding="utf-8")


def test_database_of_a_switched_off_app_needs_no_secret(tmp_path):
    store = _store(tmp_path, lambda inv: _switch_off_app(inv, "aquasec"))
    wanted = gateway_secret_map(Settings(_env_file=None), store.current)
    assert db_env_key("aquasec", "db") not in wanted
    assert db_env_key("sonarqube", "db") in wanted


def test_switched_off_database_needs_no_secret(tmp_path):
    store = _store(tmp_path, lambda inv: _switch_off_component(inv, "sonarqube", "db"))
    wanted = gateway_secret_map(Settings(_env_file=None), store.current)
    assert db_env_key("sonarqube", "db") not in wanted


def test_every_rendered_database_still_gets_its_secret(tmp_path):
    def edit(inv: Path) -> None:
        _switch_off_app(inv, "aquasec")
        _switch_off_component(inv, "sonarqube", "db")

    store = _store(tmp_path, edit)
    settings = Settings(_env_file=None)
    rendered = render_gateway_config(store.current, settings)
    wanted = gateway_secret_map(settings, store.current)
    for key in wanted:
        if key.startswith("SENTINEL_DB_"):
            assert "${env:" + key + "}" in rendered, key
    assert "${env:" + db_env_key("bitbucket", "db") + "}" in rendered
