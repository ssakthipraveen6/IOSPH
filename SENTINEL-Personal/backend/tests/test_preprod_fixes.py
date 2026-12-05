"""Pre-production fixes (3 Dec 2026): retention purge, windowed queries, worker
timeouts, view switches closing their APIs, and the PostgreSQL pool settings."""
import gzip
import json
import os
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.db import Base, pool_options
from sentinel.inventory.loader import InventoryStore
from sentinel.worker import Job, JobContext, Scheduler

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def _db(tmp_path):
    import sentinel.models  # noqa: F401  (registers every table)

    engine = create_engine(f"sqlite:///{tmp_path / 'r.db'}")
    Base.metadata.create_all(engine)
    return engine


# --- 1. retention ---------------------------------------------------------------

def test_purge_keeps_open_items_and_recent_history(tmp_path):
    from sentinel.alerts.engine import AlertRow
    from sentinel.approvals.requests import RequestRow
    from sentinel.audit import AuditEvent
    from sentinel.correlate.engine import ProblemRow
    from sentinel.itsm.models import ChangeRow
    from sentinel.maintenance import MaintenanceWindowRow
    from sentinel.retention import purge_old_history

    engine = _db(tmp_path)
    old = NOW - timedelta(days=200)
    new = NOW - timedelta(days=5)

    def prob(pid, status, at):
        return ProblemRow(id=pid, status=status, root="jenkins/c1", layer="app", confidence=0.5, started_at=at)

    with Session(engine) as s:
        s.add_all([
            prob("p-old-resolved", "resolved", old),
            prob("p-old-open", "open", old),
            prob("p-new-resolved", "resolved", new),
            AlertRow(id="a-old", rule_id="r", component_id="c", started_at=old, ended_at=old, severity="warning"),
            AlertRow(id="a-firing", rule_id="r", component_id="c", started_at=old, ended_at=None, severity="warning"),
            ChangeRow(number="CHG-old", ci="CI", short_description="x", state="Closed", planned_start=old, closed_at=old),
            ChangeRow(number="CHG-span", ci="CI", short_description="x", state="Closed", planned_start=old, planned_end=new),
            RequestRow(id="r-old-done", kind="incident", requested_by="x", state="sent", created_at=old),
            RequestRow(id="r-old-pending", kind="incident", requested_by="x", state="pending", created_at=old),
            MaintenanceWindowRow(id="m-old", scope={}, start=old, end=old, reason="x", created_by="x"),
            MaintenanceWindowRow(id="m-open", scope={}, start=old, end=None, reason="x", created_by="x"),
            AuditEvent(at=NOW - timedelta(days=400), actor="a", action="x", target="t"),
            AuditEvent(at=old, actor="a", action="y", target="t"),
        ])
        s.commit()

    archive = tmp_path / "nas"
    with Session(engine) as s:
        deleted = purge_old_history(s, NOW, 180, 365, archive)
    assert deleted["problems"] == 1 and deleted["alerts"] == 1 and deleted["changes"] == 1
    assert deleted["requests"] == 1 and deleted["maintenance_windows"] == 1 and deleted["audit_events"] == 1

    with Session(engine) as s:
        assert set(s.scalars(select(ProblemRow.id))) == {"p-old-open", "p-new-resolved"}
        assert set(s.scalars(select(AlertRow.id))) == {"a-firing"}
        assert set(s.scalars(select(ChangeRow.number))) == {"CHG-span"}
        assert set(s.scalars(select(RequestRow.id))) == {"r-old-pending"}
        assert set(s.scalars(select(MaintenanceWindowRow.id))) == {"m-open"}
        assert [a.action for a in s.scalars(select(AuditEvent))] == ["y"]

    files = list((archive / "audit").glob("audit-*.jsonl.gz"))
    assert len(files) == 1
    lines = gzip.open(files[0], "rt").read().splitlines()
    assert [json.loads(line)["action"] for line in lines] == ["x"]


def test_purge_keeps_audit_when_archive_fails(tmp_path):
    from sentinel.audit import AuditEvent
    from sentinel.retention import purge_old_history

    engine = _db(tmp_path)
    with Session(engine) as s:
        s.add(AuditEvent(at=NOW - timedelta(days=400), actor="a", action="x", target="t"))
        s.commit()
    blocker = tmp_path / "file-not-dir"
    blocker.write_text("x")
    with Session(engine) as s:
        assert purge_old_history(s, NOW, 180, 365, blocker)["audit_events"] == 0
        assert s.scalars(select(AuditEvent)).first() is not None


# --- 2. windowed queries -----------------------------------------------------

def test_changes_between_matches_any_time_in_window(tmp_path):
    from sentinel.itsm.models import ChangeRow, changes_between

    engine = _db(tmp_path)
    d = lambda days: NOW + timedelta(days=days)  # noqa: E731
    with Session(engine) as s:
        s.add_all([
            ChangeRow(number="old", ci="CI", short_description="x", state="Closed", planned_start=d(-100), closed_at=d(-99)),
            ChangeRow(number="recent", ci="CI", short_description="x", state="Closed", planned_start=d(-3), closed_at=d(-2)),
            ChangeRow(number="spans", ci="CI", short_description="x", state="Implement", planned_start=d(-50), planned_end=d(50)),
            ChangeRow(number="future", ci="CI", short_description="x", state="New", planned_start=d(10), planned_end=d(11)),
            ChangeRow(number="far", ci="CI", short_description="x", state="New", planned_start=d(200)),
        ])
        s.commit()
        got = {c.number for c in s.scalars(changes_between(d(-30), d(30)))}
        assert got == {"recent", "spans", "future"}
        assert {c.number for c in s.scalars(changes_between(NOW, NOW))} == {"spans"}


# --- 4. worker ----------------------------------------------------------------

def _ctx():
    return JobContext(settings=Settings(), inventory_store=InventoryStore(os.devnull), writer=MetricWriter([]))


class _Lock:
    held = True

    def acquire(self) -> bool:
        return True


def test_hung_job_does_not_block_the_tick_or_start_twice():
    release = threading.Event()
    calls = {"slow": 0, "fast": 0}

    def slow(_ctx):
        calls["slow"] += 1
        release.wait(5)

    def fast(_ctx):
        calls["fast"] += 1

    t = [0.0]
    sched = Scheduler(
        [Job("slow", 10, slow, timeout_s=0.2), Job("fast", 10, fast)],
        _Lock(),
        ctx_factory=_ctx,
        clock=lambda: t[0],
    )
    start = datetime.now()
    sched.tick()
    assert (datetime.now() - start).total_seconds() < 2  # did not wait for the hung job
    assert sched.failures["slow"] == 1 and calls["fast"] == 1

    t[0] += 20
    sched.tick()
    assert calls["slow"] == 1 and calls["fast"] == 2  # still running, so not started again
    assert sched.overruns["slow"] == 1

    release.set()
    sched._inflight["slow"].result(timeout=5)
    t[0] += 20
    sched.tick()
    assert calls["slow"] == 2


# --- 5. view switches close their APIs ----------------------------------------

def test_view_off_closes_its_api(tmp_path, monkeypatch):
    from tests.api.test_env_toggle import PROD, _app
    from tests.api.test_validation2_fixes import _auth_client

    client = _auth_client(_app(tmp_path, monkeypatch))
    client.cookies.set("sentinel_csrf", "t0k")
    h = {"X-CSRF-Token": "t0k", **PROD}
    assert client.get("/api/management", headers=PROD).status_code == 200
    assert client.put("/api/switches/view/management", json={"on": False, "reason": "t"}, headers=h).status_code == 200
    r = client.get("/api/management", headers=PROD)
    assert r.status_code == 403 and "switched off" in r.json()["detail"]
    # The Features page keeps working, so the view can be switched back on.
    assert client.put("/api/switches/view/management", json={"on": True, "reason": "t"}, headers=h).status_code == 200
    assert client.get("/api/management", headers=PROD).status_code == 200


def test_shared_api_stays_open_while_one_view_is_on(tmp_path, monkeypatch):
    from tests.api.test_env_toggle import PROD, _app
    from tests.api.test_validation2_fixes import _auth_client

    client = _auth_client(_app(tmp_path, monkeypatch))
    client.cookies.set("sentinel_csrf", "t0k")
    h = {"X-CSRF-Token": "t0k", **PROD}
    client.put("/api/switches/view/problems", json={"on": False, "reason": "t"}, headers=h)
    assert client.get("/api/problems", headers=PROD).status_code == 200  # impact, incidents and correlation still on
    for v in ("impact", "incidents", "correlation"):
        client.put(f"/api/switches/view/{v}", json={"on": False, "reason": "t"}, headers=h)
    assert client.get("/api/problems", headers=PROD).status_code == 403


def test_every_gated_view_id_exists():
    from sentinel.api.switches import ALL_VIEW_IDS
    from sentinel.api.view_gate import API_VIEWS

    assert {v for views in API_VIEWS.values() for v in views} <= set(ALL_VIEW_IDS)


# --- 6. pool settings -------------------------------------------------------

def test_pool_options_from_settings(monkeypatch):
    monkeypatch.setenv("SENTINEL_DB_POOL_SIZE", "15")
    opts = pool_options(Settings())
    assert opts == {"pool_size": 15, "max_overflow": 20, "pool_timeout": 30, "pool_recycle": 1800}


# --- zombie fix runs ---------------------------------------------------------

def test_stuck_fix_run_is_closed(tmp_path):
    from sentinel.actions.runner import ActionRunRow
    from sentinel.approvals.requests import RequestRow
    from sentinel.retention import close_stuck_runs

    engine = _db(tmp_path)
    with Session(engine) as s:
        s.add(RequestRow(id="req", kind="fix_action", requested_by="a", state="running"))
        for rid, age in (("old", 3), ("fresh", 0.5)):
            at = NOW - timedelta(hours=age)
            s.add(ActionRunRow(id=rid, request_id="req", component_id="c", action_id="a", state="running",
                               started_at=at, ended_at=at, run_by="a"))
        s.commit()
        assert close_stuck_runs(s, NOW) == 1
        assert s.get(ActionRunRow, "old").state == "failed"
        assert s.get(ActionRunRow, "fresh").state == "running"
        assert s.get(RequestRow, "req").state == "failed"


# --- 7. caches ------------------------------------------------------------------

def test_component_states_are_shared_for_a_few_seconds():
    from sentinel.api import topology
    from sentinel.stores.metrics import Sample

    class Metrics:
        calls = 0

        def instant(self, _q):
            Metrics.calls += 1
            return [Sample(labels={"sentinel_component": "a/b"}, value=0.0, at=datetime.now(timezone.utc), name="x")]

    m = Metrics()
    now = datetime.now(timezone.utc)
    assert topology._fetch_states(m, now)["a/b"].status == "healthy"
    topology._fetch_states(m, now)
    assert Metrics.calls == 1
    topology._states_cache.clear()
    topology._fetch_states(m, now)
    assert Metrics.calls == 2


def test_switch_save_clears_the_cache_at_once(tmp_path):
    from sentinel.inventory.loader import Inventory
    from sentinel.switches import save_switch, switches_for

    engine = _db(tmp_path)
    inv = Inventory()
    with Session(engine) as s:
        assert switches_for(s, inv, NOW).is_on("view", "logs")
        save_switch(s, "view", "logs", False, "admin", "test", None)
        assert not switches_for(s, inv, NOW).is_on("view", "logs")


# --- incident chart ------------------------------------------------------------

def test_incident_chart_is_a_png_and_optional():
    from sentinel.correlate.snapshot import incident_chart
    from sentinel.stores.metrics import Series, StoreUnavailable

    class Metrics:
        def range(self, q, start, end, step):
            assert 'sentinel_component="jenkins/c1"' in q
            return [Series(labels={}, points=[(end - timedelta(minutes=m), float(m % 3)) for m in range(60)])]

    class Down:
        def range(self, *a):
            raise StoreUnavailable("down")

    png = incident_chart(Metrics(), "jenkins/c1", NOW)
    assert png and png[:8] == b"\x89PNG\r\n\x1a\n"
    assert incident_chart(Down(), "jenkins/c1", NOW) is None
    assert incident_chart(None, "jenkins/c1", NOW) is None


def test_sent_incident_carries_the_chart(tmp_path):
    from sentinel.approvals.requests import RequestRow
    from sentinel.jobs.incidents import send_incident
    from sentinel.stores.metrics import Series

    engine = _db(tmp_path)
    draft = {"short_description": "x", "description": "y", "assignment_group": "g", "cmdb_ci": "CI", "priority": 2}
    with Session(engine) as s:
        s.add(RequestRow(id="r1", kind="incident", requested_by="sentinel", state="approved",
                         subject={"component_id": "jenkins/c1", "internal": draft, "owner": draft}))
        s.commit()

    attached = []

    class Snow:
        def open_incident_for(self, ci):
            return None

        def create_incident(self, d):
            from types import SimpleNamespace
            return SimpleNamespace(number="INC1", sys_id="1")

        def link(self, a, b):
            pass

        def attach(self, inc, name, data):
            attached.append((name, data[:4]))

    class Metrics:
        def range(self, q, start, end, step):
            return [Series(labels={}, points=[(end, 2.0), (end - timedelta(minutes=5), 0.0)])]

    assert send_incident("r1", engine, Snow(), NOW, metrics=Metrics()) == "sent"
    assert attached == [("chart.png", b"\x89PNG")]
