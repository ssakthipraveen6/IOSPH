from datetime import datetime, timezone
from pathlib import Path
import httpx
import pytest

from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.inventory.models import AppFile, Component
from sentinel.jobs.registry import (
    _archive_logs,
    _check_urls,
    _evaluate_status,
    _poll_avi,
    _poll_nas,
    _poll_packs,
    _run_checks,
)
from sentinel.packs.base import register_pack
from sentinel.secrets import configure_secrets, reset_secrets
from sentinel.stores.metrics import Sample
from sentinel.worker import JobContext, LeaderLock
from tests.conftest import copy_example_hosts


class FakeMetrics:
    def instant(self, expr: str):
        return []

    def range(self, expr: str, start, end, step_seconds: int):
        return []


def _make_ctx(tmp_path: Path, **settings_kw) -> tuple[JobContext, list[Sample]]:
    example_dir = Path(__file__).parents[3] / "fixtures/inventory-example"
    (tmp_path / "shared.yaml").write_text((example_dir / "shared.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    (apps_dir / "jenkins.yaml").write_text(
        (example_dir / "apps/jenkins.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    copy_example_hosts(apps_dir)
    store = InventoryStore(tmp_path)
    assert store.reload().errors == []
    written: list[Sample] = []

    class CaptureWriter(MetricWriter):
        def __init__(self):
            super().__init__([])

        def write(self, samples):
            written.extend(samples)

    settings = Settings(inventory_dir=tmp_path, **settings_kw)
    ctx = JobContext(
        settings=settings,
        inventory_store=store,
        writer=CaptureWriter(),
        now=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
        metrics=FakeMetrics(),
    )
    return ctx, written


def test_check_urls_and_run_checks_write_samples(tmp_path):
    ctx, written = _make_ctx(tmp_path)
    ctx.http_factory = lambda: httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text="ok"))
    )
    _check_urls(ctx)
    assert any(s.name == "url_up" for s in written)

    # custom_check writes samples
    checks_dir = tmp_path / "checks"
    checks_dir.mkdir(exist_ok=True)
    (checks_dir / "custom1.py").write_text(
        'import json\nprint(json.dumps({"status": "ok", "message": "ok", "metrics": {"custom_ok": 1.0}}))\n',
        encoding="utf-8",
    )
    comp = Component(id="custom1", kind="custom_check", name="Custom", owner_group="ops")
    ctx.inventory_store.current.components["jenkins/custom1"] = comp
    _run_checks(ctx)
    assert any(s.name == "custom_ok" for s in written)


def test_poll_avi_and_nas_skip_when_unconfigured_and_poll_when_configured(tmp_path, monkeypatch):
    ctx, written = _make_ctx(tmp_path)
    _poll_avi(ctx)
    _poll_nas(ctx)
    assert written == []

    monkeypatch.setenv("SENTINEL_SECRET_AVI_USER", "ro")
    monkeypatch.setenv("SENTINEL_SECRET_AVI_PASSWORD", "pw")
    configure_secrets(ctx.settings)
    try:
        ctx2, written2 = _make_ctx(
            tmp_path,
            avi_url="https://avi.local",
            nas_rest_url="https://nas.local",
        )
        ctx2.inventory_store.current.components["jenkins/vip"] = Component(
            id="vip", kind="avi_vs", name="VIP", owner_group="net", hosts=["jenkins-vip"]
        )
        ctx2.inventory_store.current.components["jenkins/nas"] = Component(
            id="nas", kind="nas_share", name="NAS", owner_group="storage", hosts=["nas01"]
        )

        def handler(req: httpx.Request) -> httpx.Response:
            if req.url.path == "/login":
                return httpx.Response(200, json={"ok": True})
            if req.url.path == "/api/virtualservice-inventory":
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "uuid": "vs-1",
                                "name": "jenkins-vip",
                                "runtime": {"oper_status": {"state": "OPER_UP"}},
                                "pools": [],
                            }
                        ]
                    },
                )
            if req.url.path.startswith("/api/analytics/metrics/virtualservice/"):
                return httpx.Response(200, json={"response_ms": 5.0, "errors_total": 0})
            if req.url.path == "/api/storage/volumes":
                return httpx.Response(200, json={"capacity_bytes": 1000, "used_bytes": 500})
            return httpx.Response(404)

        ctx2.http_factory = lambda: httpx.Client(transport=httpx.MockTransport(handler))
        _poll_avi(ctx2)
        _poll_nas(ctx2)
        assert any(s.name == "avi_vs_up" for s in written2)
        assert any(s.name == "nas_capacity_bytes" for s in written2)
    finally:
        reset_secrets()


def test_poll_packs_and_evaluate_status(tmp_path):
    class StubPack:
        def signals(self, app):
            return {}

        def poll(self, app, http, get_secret):
            return [
                Sample(
                    labels={"sentinel_app": app.app},
                    value=1.0,
                    at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
                    name="pack_probe_ok",
                )
            ]

        def default_rules(self):
            return []

        def version(self, app, http, get_secret):
            return {}

        def licence(self, app, http, get_secret):
            return None

    from sentinel.packs.base import pack_for

    prev = pack_for("jenkins")
    register_pack("jenkins", StubPack())
    try:
        ctx, written = _make_ctx(tmp_path)
        _poll_packs(ctx)
        assert any(s.name == "pack_probe_ok" for s in written)

        _evaluate_status(ctx)
        assert any(s.name == "sentinel_component_status" for s in written)
    finally:
        register_pack("jenkins", prev)


def test_evaluate_status_writes_sentinel_component_status_for_down_url(tmp_path):
    class UrlDownMetrics:
        def instant(self, expr: str):
            if expr == "url_up":
                return [
                    Sample(
                        labels={"sentinel_component": "jenkins/url"},
                        value=0.0,
                        at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
                    )
                ]
            return []

    ctx, written = _make_ctx(tmp_path)
    ctx.metrics = UrlDownMetrics()
    _evaluate_status(ctx)
    comp_samples = [
        s
        for s in written
        if s.name == "sentinel_component_status" and s.labels.get("sentinel_component") == "jenkins/url"
    ]
    assert len(comp_samples) == 1
    assert comp_samples[0].value == 2.0


def test_alerts_job_keeps_state_overrides_saved_rules_and_respects_maintenance(tmp_path):
    from datetime import timedelta
    from sqlalchemy import select
    from sentinel.alerts.engine import AlertEngine, AlertRow
    from sentinel.alerts.rules import AlertRuleRow
    from sentinel.db import Base, make_engine
    from sentinel.jobs.registry import _alerts
    from sentinel.maintenance import MaintenanceWindowRow

    engine = make_engine(f"sqlite:///{tmp_path / 'alerts.db'}")
    Base.metadata.create_all(engine)

    sent: list[tuple] = []

    class BlockedMetrics:
        def instant(self, expr: str):
            if expr == "jenkins_blocked_items":
                return [Sample(labels={"sentinel_component": "jenkins/controller-1"}, value=8.0, at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc))]
            return []

    # Save rule overriding pack default 'jnk-blocked' (default threshold=10 -> override threshold=5, for_s=180)
    with engine.begin() as conn:
        pass
    from sqlalchemy.orm import Session
    with Session(engine) as s:
        s.add(
            AlertRuleRow(
                id="jnk-blocked",
                name="Jenkins blocked override",
                kind="threshold",
                query="jenkins_blocked_items",
                op=">",
                threshold=5.0,
                for_s=180,
                severity="warning",
                scope={"app": "jenkins", "component": "jenkins/controller-1"},
                notify=["oncall@corp"],
                all_of=[],
            )
        )
        s.commit()

    ctx, _ = _make_ctx(tmp_path)
    ctx.engine = engine
    ctx.metrics = BlockedMetrics()
    ctx.alert_engine = AlertEngine([], ctx.metrics, send_fn=lambda a, r: sent.append((a, r)))

    t0 = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    for step in range(3):
        ctx.now = t0 + timedelta(seconds=60 * step)
        _alerts(ctx)
        assert sent == []

    ctx.now = t0 + timedelta(seconds=180)
    _alerts(ctx)
    assert len(sent) == 1
    with Session(engine) as s:
        rows = s.scalars(select(AlertRow)).all()
        assert len(rows) == 1
        assert rows[0].rule_id == "jnk-blocked"

    # Maintenance suppresses email while still recording alert
    sent.clear()
    ctx2, _ = _make_ctx(tmp_path)
    ctx2.engine = engine
    ctx2.metrics = BlockedMetrics()
    ctx2.alert_engine = AlertEngine([], ctx2.metrics, send_fn=lambda a, r: sent.append((a, r)))
    with Session(engine) as s:
        s.add(
            MaintenanceWindowRow(
                id="m1",
                scope={"component": "jenkins/controller-1"},
                start=t0 - timedelta(minutes=5),
                end=t0 + timedelta(hours=1),
                reason="patching",
                created_by="admin",
            )
        )
        s.commit()
    for step in range(4):
        ctx2.now = t0 + timedelta(seconds=60 * step)
        _alerts(ctx2)
    assert sent == []
    with Session(engine) as s:
        rows = s.scalars(select(AlertRow)).all()
        assert len(rows) >= 2


def test_default_jobs_has_all_18_jobs():
    from sentinel.jobs.registry import default_jobs

    names = {j.name for j in default_jobs()}
    expected = {
        "poll_avi",
        "check_urls",
        "poll_nas",
        "poll_packs",
        "run_checks",
        "evaluate_status",
        "alerts",
        "correlate",
        "sync_changes",
        "baselines",
        "anomalies",
        "anomaly_creep",
        "change_points",
        "log_patterns",
        "log_anomalies",
        "slo_burn",
        "db_queries",
        "backup_status",
        "reports",
        "send_pending_incidents",
        "archive_logs",
        "reload_inventory",
        "groups",
        "fleet",
        "host_changes",
        "cve_scan",
        "poll_directory",
        "gateway_config",
        "purge_history",
        "stuck_runs",
        "escalate_alerts",
        "discover_k8s_volumes",
        "missed_detections",
        "discover_service_map",
        "sync_issues",
        "sync_rota",
        "run_journeys",
        "sync_dynatrace",
    }
    assert expected == names


def test_sync_changes_not_configured_writes_job_state(tmp_path):
    from sentinel.jobs.registry import _sync_changes

    ctx, written = _make_ctx(tmp_path)
    _sync_changes(ctx)
    assert any(
        s.name == "sentinel_job_state"
        and s.labels.get("job") == "sync_changes"
        and s.labels.get("state") == "not_configured"
        for s in written
    )


def test_remaining_jobs_run_and_daily_at_utc(tmp_path, monkeypatch):
    from datetime import time as dt_time
    from sqlalchemy.orm import Session
    from sentinel.alerts.engine import AlertRow
    from sentinel.approvals.requests import RequestRow
    from sentinel.correlate.engine import ProblemRow
    from sentinel.db import Base, make_engine
    from sentinel.itsm.models import Change, ChangeRow
    from sentinel.jobs.registry import (
        _anomalies,
        _backup_status,
        _baselines,
        _change_points,
        _correlate,
        _log_patterns,
        _reports,
        _sync_changes,
    )
    from sentinel.worker import Job, Scheduler

    engine = make_engine(f"sqlite:///{tmp_path / 'jobs2.db'}")
    Base.metadata.create_all(engine)

    ctx, written = _make_ctx(tmp_path, archive_dir=tmp_path / "nas")
    ctx.engine = engine

    # sync_changes with fake snow
    class FakeSnow:
        def changes(self, cis, start, end):
            return [
                Change(
                    number="CHG100",
                    ci="CI-JENKINS-PROD",
                    short_description="Patch",
                    state="Implement",
                    planned_start=ctx.now,
                    planned_end=ctx.now,
                )
            ]

    ctx.snow = FakeSnow()
    _sync_changes(ctx)
    with Session(engine) as s:
        assert s.get(ChangeRow, "CHG100") is not None

    # correlate with open alert creates ProblemRow and pending incident RequestRow
    with Session(engine) as s:
        s.add(
            AlertRow(
                id="al-1",
                rule_id="r1",
                component_id="jenkins/controller-1",
                started_at=ctx.now,
                ended_at=None,
                severity="critical",
                last_value=1.0,
            )
        )
        s.commit()
    _correlate(ctx)
    with Session(engine) as s:
        assert len(s.scalars(__import__("sqlalchemy").select(ProblemRow)).all()) >= 1
        reqs = s.scalars(__import__("sqlalchemy").select(RequestRow)).all()
        assert any(r.kind == "incident" and r.state == "pending" for r in reqs)

    # backup_status writes backup_ok samples
    _backup_status(ctx)
    assert any(s.name == "backup_ok" for s in written)

    # baselines, anomalies, change_points, log_patterns, reports run cleanly
    _baselines(ctx)
    _anomalies(ctx)
    _change_points(ctx)
    _log_patterns(ctx)
    _reports(ctx)

    # Daily job at_utc=02:00 only runs once at >=02:00 UTC per day
    runs = []

    class HoldLock:
        held = True

        def acquire(self):
            return True

    t_ctx = [datetime(2026, 11, 29, 1, 50, tzinfo=timezone.utc)]
    daily_job = Job("baselines", 86400, lambda _c: runs.append(t_ctx[0]), at_utc=dt_time(2, 0))

    def mk():
        c, _ = _make_ctx(tmp_path)
        c.now = t_ctx[0]
        return c

    sched = Scheduler([daily_job], HoldLock(), ctx_factory=mk, clock=lambda: t_ctx[0].timestamp())
    sched.tick()
    assert len(runs) == 0  # 01:50 < 02:00

    t_ctx[0] = datetime(2026, 11, 29, 2, 5, tzinfo=timezone.utc)
    sched.tick()
    assert len(runs) == 1  # ran at 02:05

    t_ctx[0] = datetime(2026, 11, 29, 3, 0, tzinfo=timezone.utc)
    sched.tick()
    assert len(runs) == 1  # already ran today


def test_archive_logs_calls_archive_day_when_configured(tmp_path, monkeypatch):
    ctx, _ = _make_ctx(tmp_path, archive_dir=tmp_path / "archive")
    called = []

    class FakeLogStore:
        pass

    ctx.log_store = FakeLogStore()
    monkeypatch.setattr("sentinel.jobs.registry.archive_day", lambda client, day, nas_dir: called.append((day, nas_dir)))
    _archive_logs(ctx)
    assert len(called) == 1
    assert called[0][1] == tmp_path / "archive"


def test_leader_lock_resets_conn_on_error():
    class BadConn:
        def execute(self, *a, **kw):
            raise RuntimeError("db lost")

        def close(self):
            pass

    class BadEngine:
        def connect(self):
            return BadConn()

    lock = LeaderLock(BadEngine())  # type: ignore[arg-type]
    assert lock.acquire() is False
    assert lock._conn is None
    assert lock.held is False


def test_maintenance_job_holds_overrunning_change_until_30_min_after_close(tmp_path):
    from datetime import timedelta

    from sqlalchemy.orm import Session

    from sentinel.db import Base, make_engine
    from sentinel.itsm.models import ChangeRow
    from sentinel.jobs.registry import _active_windows

    engine = make_engine(f"sqlite:///{tmp_path / 'mw.db'}")
    Base.metadata.create_all(engine)
    ctx, _ = _make_ctx(tmp_path)
    ctx.engine = engine
    t0 = ctx.now - timedelta(hours=3)
    with Session(engine) as s:
        # Planned for one hour, still being worked on two hours later.
        s.add(ChangeRow(number="CHG1", ci="CI-JNK-DB-01", short_description="DB upgrade", state="Implement",
                        planned_start=t0, planned_end=t0 + timedelta(hours=1), actual_start=t0))
        # Scheduled for later: must not hold anything yet.
        s.add(ChangeRow(number="CHG2", ci="CI-JNK-CTL-01", short_description="Patch", state="Scheduled",
                        planned_start=ctx.now + timedelta(hours=2), planned_end=ctx.now + timedelta(hours=3)))
        s.commit()

    windows, comps = _active_windows(ctx)
    assert [w.id for w in windows] == ["chg:CHG1"]
    assert "jenkins/db" in comps

    with Session(engine) as s:
        row = s.get(ChangeRow, "CHG1")
        row.state = "Closed"
        row.closed_at = ctx.now - timedelta(minutes=35)
        s.commit()
    windows, comps = _active_windows(ctx)
    assert windows == [] and comps == set()



def test_escalate_alerts_mails_secondary_from_rota_once(tmp_path, monkeypatch):
    from datetime import date, timedelta

    from sqlalchemy.orm import Session

    from sentinel.alerts.engine import AlertRow
    from sentinel.db import Base, make_engine
    from sentinel.jobs import registry
    from sentinel.oncall.rota import Shift, save_rota

    engine = make_engine(f"sqlite:///{tmp_path / 'esc.db'}")
    Base.metadata.create_all(engine)
    ctx, _ = _make_ctx(tmp_path, smtp_host="relay", oncall_region="UTC", escalation_after_min=15)
    ctx.engine = engine
    with Session(engine) as s:
        save_rota(s, [Shift(date(2026, 11, 29), "UTC", "p@corp", "sec@corp", "m@corp")])
        s.add(AlertRow(id="a1", rule_id="r", component_id="jenkins/db", severity="critical",
                       started_at=ctx.now - timedelta(minutes=20)))
        s.add(AlertRow(id="a2", rule_id="r", component_id="jenkins/db", severity="critical",
                       started_at=ctx.now - timedelta(minutes=20), acknowledged_by="op"))
        s.add(AlertRow(id="a3", rule_id="r", component_id="jenkins/db", severity="critical",
                       started_at=ctx.now - timedelta(minutes=5)))
        s.commit()

    sent: list[tuple] = []
    import sentinel.alerts.notify as notify

    monkeypatch.setattr(notify, "send_email", lambda settings, subject, body, to, *a, **k: sent.append((subject, tuple(to))) or True)
    registry._escalate_alerts(ctx)
    registry._escalate_alerts(ctx)  # the second tick must not mail again
    assert len(sent) == 1 and sent[0][1] == ("sec@corp",)
    with Session(engine) as s:
        assert s.get(AlertRow, "a1").escalated_at is not None
        assert s.get(AlertRow, "a2").escalated_at is None
        assert s.get(AlertRow, "a3").escalated_at is None
