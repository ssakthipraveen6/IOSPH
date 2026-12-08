from datetime import datetime, timezone  # noqa: F401
from pathlib import Path
import pytest

from sentinel.actions.runner import ActionRunner
from sentinel.approvals.requests import Request
from sentinel.config import Settings
from sentinel.demo.guard import DemoActionBlocked
from sentinel.demo.correlation_seed import _HISTORY
from sentinel.demo.seed import purge_demo, seed_demo
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import IncidentDraft
from sentinel.itsm.servicenow import ServiceNow

ROOT = Path(__file__).parents[3]


def test_seed_refuses_in_prod_or_when_demo_env_off(tmp_path):
    s_prod = Settings(environment="prod", demo_env=True, database_url=f"sqlite:///{tmp_path / 'p.db'}", _env_file=None)
    with pytest.raises(RuntimeError):
        seed_demo(s_prod)

    s_off = Settings(environment="staging", demo_env=False, database_url=f"sqlite:///{tmp_path / 'o.db'}", _env_file=None)
    with pytest.raises(RuntimeError):
        seed_demo(s_off)


def test_seed_and_purge_are_clean_and_idempotent(tmp_path):
    s = Settings(
        environment="staging",
        demo_env=True,
        demo_inventory_dir=ROOT / "fixtures/inventory-demo",
        database_url=f"sqlite:///{tmp_path / 'demo.db'}",
        _env_file=None,
    )
    counts = seed_demo(s, reset=True)
    assert counts["problems"] == 4
    assert counts["correlation_problems"] == 6
    assert counts["alerts"] == 15
    assert counts["correlation_alerts"] == 22
    assert counts["discovered_links"] == 15
    assert counts["agents"] >= 115

    purged1 = purge_demo(s)
    assert counts["verdict_history"] == len(_HISTORY) and counts["missed_incidents"] == 3
    assert purged1["problems"] == 10 + len(_HISTORY)
    assert purged1["missed_detections"] == 3
    assert purged1["alerts"] == 37
    assert purged1["discovered_links"] == 15
    assert purged1["agents"] >= 115

    purged2 = purge_demo(s)
    assert purged2["problems"] == 0
    assert purged2["alerts"] == 0
    assert purged2["discovered_links"] == 0


def test_demo_actions_and_itsm_are_blocked():
    inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory
    runner = ActionRunner(inv, executors={"jenkins": lambda *a, **kw: None})
    req = Request(
        id="demo-req-x",
        kind="fix_action",
        subject={"component_id": "demo-jenkins/controller-1", "action_id": "demo-restart-ctl"},
        priority=None,
        risk="low",
        requested_by="op",
        state="approved",
        approvals=[{"by": "mgr", "role": "manager"}],
    )
    with pytest.raises(DemoActionBlocked, match="Demo item: not run"):
        runner.run(req)

    snow = ServiceNow("https://snow.invalid", "u", "p")
    with pytest.raises(DemoActionBlocked, match="Demo item: not run"):
        snow.create_incident(
            IncidentDraft(
                short_description="Test",
                description="Test",
                assignment_group="ops",
                cmdb_ci="DEMO-CI-JENKINS",
                priority=2,
            )
        )
