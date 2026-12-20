"""Tests for E1.3 Drain3 state serialization/restore and E2.2 action/read-only secret separation."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.predict.log_patterns import PatternMiner
from sentinel.setup_check import check_action_secret_separation


def test_drain3_state_round_trip():
    now = datetime(2026, 12, 21, 0, 0, tzinfo=timezone.utc)
    m1 = PatternMiner()
    f1 = m1.mine("jenkins/url", ["ERROR timeout connecting to db-01"], now)
    assert f1 and f1[0].flag == "new"
    blob = m1.dump_state()

    m2 = PatternMiner()
    m2.load_state(blob)
    later = datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)
    f2 = m2.mine("jenkins/url", ["ERROR timeout connecting to db-01"], later)
    assert f2
    # Preserved original first_seen across simulated restart, so no longer "new" after 5h
    assert f2[0].first_seen == now
    assert f2[0].flag is None


def test_action_secret_separation_catches_overlap():
    store = InventoryStore(Path("../fixtures/inventory-example"))
    store.reload()
    # Pick a real read-only URL secret from inventory
    ro_secret = next(
        c.secret for app in store.current.apps.values() for c in app.components if c.kind == "url" and c.secret
    )
    settings_bad = Settings(jenkins_token_secret=ro_secret)
    gaps = check_action_secret_separation(settings_bad, store.current)
    assert len(gaps) == 1
    assert ro_secret in gaps[0].what

    settings_ok = Settings(jenkins_token_secret="distinct-fix-action-secret")
    assert check_action_secret_separation(settings_ok, store.current) == []
