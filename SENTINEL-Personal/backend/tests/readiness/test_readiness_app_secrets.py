"""Each app's readiness row names only that app's own secrets (go-live fixes, step 4).

Seen in the 8 Dec rehearsal: SonarQube's "Database receivers" row said
"Secret 'aquasec-db-readonly' cannot be read".
"""
import shutil
from datetime import datetime, timezone
from pathlib import Path

from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.readiness import Evidence, evaluate

ROOT = Path(__file__).parents[3]
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def _real_looking_inventory(tmp_path: Path):
    inv = tmp_path / "inventory"
    shutil.copytree(ROOT / "fixtures" / "inventory-example", inv)
    for f in list(inv.rglob("*.yaml")) + list(inv.rglob("*.ini")):
        f.write_text(f.read_text(encoding="utf-8").replace(".example.internal", ".bank.local"), encoding="utf-8")
    store = InventoryStore(inv)
    assert store.reload().errors == []
    return store.current


def test_database_row_names_only_its_own_missing_secret(tmp_path):
    inv = _real_looking_inventory(tmp_path)

    def fetch(name: str) -> str:
        if name == "aquasec-db-readonly":
            raise KeyError(name)
        return "secret-value"

    settings = Settings(_env_file=None, environment="staging")
    states = evaluate(settings, inv, Evidence(), fetch_secret=fetch, now=NOW)
    rows = {s.app: s for s in states if s.source == "databases"}
    assert rows["aquasec"].state == "secret_missing"
    assert "aquasec-db-readonly" in rows["aquasec"].reason
    assert rows["sonarqube"].state == "no_data"
    assert "aquasec" not in rows["sonarqube"].reason
