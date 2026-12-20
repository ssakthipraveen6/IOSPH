from datetime import datetime, timezone
from pathlib import Path

from sentinel.correlate.engine import Alert, DependencyGraph, correlate
from sentinel.inventory.loader import InventoryStore


def test_teams_yaml_and_sso_shared_rule(tmp_path):
    (tmp_path / "apps").mkdir()
    (tmp_path / "teams.yaml").write_text(
        "teams:\n  - id: platform-ci\n    emails:\n      - ci@example.internal\n    servicenow_group: SN-CI\n",
        encoding="utf-8",
    )
    store = InventoryStore(tmp_path)
    res = store.reload()
    assert res.errors == []
    assert "platform-ci" in res.inventory.teams
    assert res.inventory.teams["platform-ci"].emails == ["ci@example.internal"]

    # Test sso_shared correlation rule on example inventory
    ex_dir = Path(__file__).parents[3] / "fixtures" / "inventory-example"
    ex_store = InventoryStore(ex_dir)
    ex_store.reload()
    inv = ex_store.everything
    now = datetime.now(timezone.utc)
    alerts = [
        Alert(id="a1", rule_id="r1", component_id="shared/corp-sso", started_at=now, ended_at=None, severity="warning", last_value=2.5),
        Alert(id="a2", rule_id="r2", component_id="argocd/url", started_at=now, ended_at=None, severity="critical", last_value=500),
        Alert(id="a3", rule_id="r3", component_id="github/url", started_at=now, ended_at=None, severity="critical", last_value=500),
    ]
    probs = correlate(
        alerts,
        DependencyGraph(inv),
        [],
        now,
        inventory=inv,
        sso_slow_shared={"corp-sso"},
    )
    assert any(p.root == "shared/corp-sso" and p.layer == "network" for p in probs)
