from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertEngine
from sentinel.config import Settings
from sentinel.correlate.risks import runway_risks
from sentinel.db import Base
import sentinel.fleet  # noqa: F401
from sentinel.demo.logs import DemoLogStore
from sentinel.inventory.depmap import build_dependency_map
from sentinel.inventory.loader import InventoryStore
from sentinel.jobs.predict_jobs import _log_anomalies, _log_patterns, _slo_burn
from sentinel.predict.store import AnomalyRow
from sentinel.stores.logs import CountRow, LogLine, LogQuery
from sentinel.stores.metrics import Sample
from sentinel.worker import JobContext

ROOT = Path(__file__).parents[3]


def test_demo_log_store_counts():
    store = DemoLogStore(ROOT / "fixtures/inventory-demo")
    now = datetime.now(timezone.utc)
    rows = store.counts(LogQuery(start=now - timedelta(hours=1), end=now, app="demo-jenkins"), by=["component"], step_seconds=300)
    assert len(rows) > 0
    assert all(r.total >= r.errors for r in rows)


def test_log_anomalies_and_new_exception(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'log_anom.db'}")
    Base.metadata.create_all(engine)
    inv_store = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo")
    inv_store.reload()
    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)

    class _MockLogs:
        def counts(self, q, by, step_seconds=300):
            out = []
            # 24 baseline buckets with 1 error, then 3 recent buckets with 40 errors
            for i in range(24):
                t = now - timedelta(hours=6) + timedelta(minutes=5 * i)
                out.append(CountRow(bucket=t, key=("demo-jenkins/controller-1",), total=100, errors=1))
            for i in range(3):
                t = now - timedelta(minutes=10 - 5 * i)
                out.append(CountRow(bucket=t, key=("demo-jenkins/controller-1",), total=100, errors=45))
            return out

        def search(self, q):
            return [
                LogLine(
                    at=now - timedelta(minutes=1),
                    app="demo-jenkins",
                    component="demo-jenkins/controller-1",
                    host="demo-jnk-ctl-01",
                    level="ERROR",
                    message="NullPointerException: BuildStep failed at line 42",
                    attributes={},
                )
            ]

    ctx = JobContext(
        settings=Settings(environment="staging", _env_file=None),
        inventory_store=inv_store,
        writer=type("W", (), {"write": lambda *_: None})(),  # type: ignore[arg-type]
        now=now,
        engine=engine,
        log_store=_MockLogs(),
    )
    _log_anomalies(ctx)
    _log_patterns(ctx)

    with Session(engine) as s:
        rows = s.scalars(select(AnomalyRow)).all()
        sigs = {r.signal for r in rows}
        assert "logs.errors" in sigs
        assert "logs.error_ratio" in sigs
        assert "logs.pattern" in sigs
        pat = next(r for r in rows if r.signal == "logs.pattern")
        assert pat.confidence == "medium"
        assert pat.explain and pat.explain.get("flag") == "new_exception"


def test_runway_watch_and_act_levels():
    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory
    dep = build_dependency_map(inv)
    items = [
        {"host": "demo-jnk-ctl-01", "mount": "/", "metric": "disk_used_pct", "current_pct": 80.0, "slope_pct_per_day": 2.0, "hits_limit_at": (now + timedelta(days=10)).isoformat()},
        {"host": "demo-jnk-ctl-01", "mount": "/var", "metric": "disk_used_pct", "current_pct": 84.0, "slope_pct_per_day": 8.0, "hits_limit_at": (now + timedelta(days=2)).isoformat()},
    ]
    risks = runway_risks(items, dep, now)
    by_item = {r["item"]: r for r in risks}
    assert by_item["demo-jnk-ctl-01 /"]["level"] == "watch"
    assert by_item["demo-jnk-ctl-01 /var"]["level"] == "act"


def test_slo_burn_job():
    inv_store = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo")
    inv_store.reload()
    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)

    class _BurnMetrics:
        def instant(self, query, extra_filters=None):
            return [Sample(labels={}, value=0.05, at=now)]

    eng = AlertEngine(rules=[], metrics=None, send_fn=lambda _a, _r: None, resolving_s=0)  # type: ignore[arg-type]
    ctx = JobContext(
        settings=Settings(environment="staging", _env_file=None),
        inventory_store=inv_store,
        writer=type("W", (), {"write": lambda *_: None})(),  # type: ignore[arg-type]
        now=now,
        metrics=_BurnMetrics(),  # type: ignore[arg-type]
        state={"alert_engine": eng},
    )
    _slo_burn(ctx)
    firing = eng.firing_alerts()
    assert len(firing) > 0
    assert all(a.rule_id.endswith("/burn") for a in firing)
