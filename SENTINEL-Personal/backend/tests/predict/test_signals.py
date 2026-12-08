from pathlib import Path

from sentinel.inventory.anomaly_config import AnomalyConfig
from sentinel.inventory.loader import InventoryStore
from sentinel.predict.signals import catalogue

ROOT = Path(__file__).parents[3]


def test_signal_catalogue_from_demo_inventory():
    inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory
    specs = catalogue(inv)
    ids = {s.id for s in specs}
    assert "host.cpu" in ids
    assert "host.mem" in ids
    assert "host.disk" in ids
    assert "url.total_time" in ids
    assert "avi.latency" in ids
    assert "logs.errors" in ids

    # Disabled family excludes its signals
    cfg = AnomalyConfig.model_validate({"families": {"logs": False}})
    specs_no_logs = catalogue(inv, cfg)
    assert all(s.family != "logs" for s in specs_no_logs)
