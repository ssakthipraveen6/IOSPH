from pathlib import Path
from sentinel.config import Settings
from sentinel.flows import all_flows, render_ports_md
from sentinel.inventory.loader import InventoryStore


def test_ports_md_is_current():
    root = Path(__file__).parents[2]
    store = InventoryStore(root / "fixtures/inventory-example")
    assert store.reload().errors == []
    settings = Settings(inventory_dir=root / "fixtures/inventory-example")
    expected = render_ports_md(all_flows(settings, store.current))
    committed = (root / "infra" / "deploy" / "PORTS.md").read_text(encoding="utf-8")
    assert committed.strip() == expected.strip()
