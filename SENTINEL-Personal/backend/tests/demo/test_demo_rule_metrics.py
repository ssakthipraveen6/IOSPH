"""Every metric a pack's alert rules read has sample data in STG_DEMO when the demo has an app on
that pack (20 Dec round 6: 17 rule metrics had none, so their tiles and alerts were empty in DEMO)."""
from datetime import datetime, timezone
from pathlib import Path
import re

import yaml

from sentinel.demo.catalog import generate_all
from sentinel.inventory.loader import InventoryStore

ROOT = Path(__file__).parents[3]
PACKS = ROOT / "backend" / "sentinel" / "packs"
_NOT_METRICS = {"by", "and", "on", "or", "max", "min", "sum", "avg", "count", "sentinel_app", "member", "node"}


def _rule_metrics(pack: str) -> set[str]:
    f = PACKS / pack / "rules.yaml"
    if not f.exists():
        return set()
    data = yaml.safe_load(f.read_text(encoding="utf-8")) or []
    rules = data if isinstance(data, list) else data.get("rules", [])
    out: set[str] = set()
    for r in rules:
        q = re.sub(r'"[^"]*"', "", str(r.get("query") or r.get("expr") or ""))
        out |= {m for m in re.findall(r"\b([a-z][a-z0-9_]+)\b", q) if "_" in m and m not in _NOT_METRICS}
    return out


def test_demo_has_data_for_every_rule_metric_of_its_packs():
    inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory
    now = datetime.now(timezone.utc)
    names = {s.name for s in generate_all(inv, now, now=now)}
    packs = {getattr(a, "pack", None) for a in inv.apps.values() if a.enabled} - {None}
    missing = sorted((p, m) for p in packs for m in _rule_metrics(p) if m not in names)
    assert missing == [], f"rule metrics with no demo data: {missing}"


def test_demo_credentials_table_has_a_near_expiry_and_a_rotation_failure():
    inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory
    now = datetime.now(timezone.utc)
    ss = generate_all(inv, now, now=now)
    days = [s.value for s in ss if s.name == "sentinel_credential_days_left"]
    assert min(days) <= 14
    assert any(s.value == 0.0 for s in ss if s.name == "sentinel_credential_rotation_ok")
    assert all(s.labels["sentinel_app"].startswith("demo-") for s in ss if s.name.startswith("sentinel_credential_"))
