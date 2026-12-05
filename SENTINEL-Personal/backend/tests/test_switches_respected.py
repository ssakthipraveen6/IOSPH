"""Tests verifying that switched-off items are never polled, counted, alerted, correlated, or reported."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

from sentinel.alerts.engine import Alert, AlertEngine
from sentinel.alerts.rules import AlertRule
from sentinel.collect.gateway_config import render_gateway_config
from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.correlate.engine import correlate
from sentinel.health.evaluator import evaluate as evaluate_health
from sentinel.health.rollup import ComponentState, app_status
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.loader import Inventory, InventoryStore
from sentinel.inventory.models import AppFile, Component, LogRule
from sentinel.jobs.registry import _check_urls, _poll_avi, _poll_nas, _poll_packs, _run_checks
from sentinel.reports.render import render_report
from sentinel.slo import SLO, burn
from sentinel.stores.metrics import MetricsClient, Sample
from sentinel.switches import SwitchState, Switches
from sentinel.worker import Job, JobContext, Scheduler


def _now() -> datetime:
    return datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def _switches(off: dict[tuple[str, str], str] | None = None, inv: Inventory | None = None) -> Switches:
    admin_states = {}
    for (kind, key), reason in (off or {}).items():
        admin_states[f"{kind}:{key}"] = SwitchState(on=False, source="admin", by="admin", reason=reason)
    return Switches({}, admin_states, inv or Inventory(), _now())


class _RecordingHttp:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, **kwargs):
        self.calls.append(("GET", str(url)))
        raise AssertionError("HTTP should not be called for switched-off targets")

    def post(self, url, **kwargs):
        self.calls.append(("POST", str(url)))
        raise AssertionError("HTTP should not be called for switched-off targets")

    def request(self, method, url, **kwargs):
        self.calls.append((method, str(url)))
        raise AssertionError("HTTP should not be called for switched-off targets")


class _FakeWriter:
    def __init__(self) -> None:
        self.samples: list[Sample] = []

    def write(self, samples: list[Sample]) -> None:
        self.samples.extend(samples)


class _DummyLock:
    held = True

    def acquire(self) -> bool:
        return True


def test_paused_job_does_not_run_and_records_disabled_metric():
    ran = []
    writer = _FakeWriter()
    sw = _switches({("job", "my_job"): "paused for maintenance"})

    def _ctx_factory() -> JobContext:
        return JobContext(
            settings=Settings(),
            inventory_store=InventoryStore(Path(".")),
            writer=writer,  # type: ignore[arg-type]
            now=_now(),
        )

    sched = Scheduler(
        jobs=[Job("my_job", 60, lambda ctx: ran.append(ctx.now))],
        lock=_DummyLock(),
        ctx_factory=_ctx_factory,
    )
    sched._state["switches"] = sw
    sched.tick()

    assert ran == []
    disabled_samples = [
        s for s in writer.samples
        if s.name == "sentinel_job_last_run" and s.labels.get("job") == "my_job" and s.labels.get("state") == "disabled"
    ]
    assert len(disabled_samples) == 1


def test_switched_off_targets_are_not_polled(tmp_path):
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        enabled=False,
        reason="off",
        components=[
            Component(id="url", kind="url", name="UI", owner_group="devops", hosts=["https://jenkins.local"]),
            Component(id="vip", kind="avi_vs", name="VIP", owner_group="netops", hosts=["vs-jenkins"]),
            Component(id="nas", kind="nas_share", name="NAS", owner_group="storage", hosts=["/vol/jenkins"]),
            Component(id="chk", kind="custom_check", name="Check", owner_group="devops"),
        ],
    )
    checks_dir = tmp_path / "checks"
    checks_dir.mkdir(parents=True)
    (checks_dir / "chk.py").write_text("print('should not run')\n", encoding="utf-8")

    inv = Inventory(
        apps={"jenkins": app},
        components={f"jenkins/{c.id}": c for c in app.components},
    )
    store = InventoryStore(tmp_path)
    store._current = inv

    http = _RecordingHttp()
    writer = _FakeWriter()
    sw = Switches({}, {}, inv, _now())
    ctx = JobContext(
        settings=Settings(
            inventory_dir=tmp_path,
            avi_url="https://avi.local",
            nas_rest_url="https://nas.local",
        ),
        inventory_store=store,
        writer=writer,  # type: ignore[arg-type]
        now=_now(),
        http_factory=lambda: http,  # type: ignore[arg-type]
        state={"switches": sw},
    )

    _check_urls(ctx)
    _poll_avi(ctx)
    _poll_nas(ctx)
    _run_checks(ctx)
    _poll_packs(ctx)

    assert http.calls == []
    assert writer.samples == []


def test_gateway_config_excludes_switched_off_apps_and_log_rules():
    app_on = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        components=[
            Component(id="db", kind="database", name="DB", owner_group="dba", hosts=["db-on.local"]),
            Component(id="vip", kind="avi_vs", name="VIP", owner_group="netops", hosts=["vs-on"]),
        ],
        log_rules=[LogRule(source="avi", sample_percent=20)],
    )
    app_off = AppFile(
        app="teamcity",
        name="TeamCity",
        owner_group="devops",
        snow_ci="CI-TC",
        enabled=False,
        components=[
            Component(id="db", kind="database", name="DB", owner_group="dba", hosts=["db-off.local"]),
            Component(id="vip", kind="avi_vs", name="VIP", owner_group="netops", hosts=["vs-off"]),
        ],
        log_rules=[LogRule(source="avi", sample_percent=20)],
    )
    inv = Inventory(
        apps={"jenkins": app_on, "teamcity": app_off},
        components={
            "jenkins/db": app_on.components[0],
            "jenkins/vip": app_on.components[1],
            "teamcity/db": app_off.components[0],
            "teamcity/vip": app_off.components[1],
        },
    )
    sw = Switches({}, {}, inv, _now())
    cfg = render_gateway_config(inv, Settings(), switches=sw)

    assert "db-on.local" in cfg
    assert "vs-on" in cfg
    assert "db-off.local" not in cfg
    assert "vs-off" not in cfg


def test_health_rollup_excludes_disabled_components_and_handles_disabled_app():
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        components=[
            Component(id="web", kind="url", name="Web", owner_group="devops", hosts=["https://j.local"]),
            Component(id="old", kind="url", name="Old", owner_group="devops", hosts=["https://old.local"], enabled=False),
        ],
    )
    inv = Inventory(apps={"jenkins": app}, components={"jenkins/web": app.components[0], "jenkins/old": app.components[1]})
    sw = Switches({}, {}, inv, _now())

    states = {
        "jenkins/web": ComponentState(component_id="jenkins/web", status="healthy", last_seen=_now()),
        "jenkins/old": ComponentState(component_id="jenkins/old", status="critical", last_seen=_now()),
    }
    health = app_status("jenkins", states, inv, switches=sw)
    assert health.status == "healthy"
    assert health.counts["disabled"] == 1
    assert health.counts["critical"] == 0

    # When entire app is off
    sw_app_off = _switches({("app", "jenkins"): "off"}, inv)
    health_off = app_status("jenkins", states, inv, switches=sw_app_off)
    assert health_off.status == "disabled"


def test_alerts_and_correlation_ignore_switched_off_targets():
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        components=[
            Component(id="web", kind="url", name="Web", owner_group="devops", enabled=False),
        ],
    )
    inv = Inventory(apps={"jenkins": app}, components={"jenkins/web": app.components[0]})
    sw = Switches({}, {}, inv, _now())

    class _Metrics:
        def instant(self, query):
            return [Sample(labels={"sentinel_component": "jenkins/web"}, value=0.0, at=_now(), name="url_up")]

    rule = AlertRule(
        id="url_down_jenkins_web",
        name="Web down",
        kind="threshold",
        query='url_up{sentinel_component="jenkins/web"}',
        op="<",
        threshold=1.0,
        for_s=0,
        severity="critical",
        scope={"app": "jenkins", "component": "jenkins/web"},
    )
    engine = AlertEngine([rule], _Metrics(), switches=sw)
    engine.tick(_now())
    assert engine.firing_alerts() == []

    # Correlation ignores switched-off components
    alert = Alert(
        id="a1",
        rule_id="r1",
        component_id="jenkins/web",
        started_at=_now(),
        ended_at=None,
        severity="critical",
    )
    problems = correlate([alert], DependencyGraph(inv), [], _now(), inventory=inv, switches=sw)
    assert problems == []


def test_slo_and_reports_exclude_disabled_time():
    slo = SLO(app="jenkins", objective=99.0, window_days=10)
    # 10 days = 14400 min. If disabled for 1440 min (24h), active window is 12960 min.
    # 129.6 min downtime in 12960 min = 1% downtime = 99.0% SLI.
    res = burn(slo, downtime_min=129.6, disabled_min=1440.0)
    assert res["sli"] == 99.0
    assert res["disabled_hours"] == 24.0

    html = render_report(
        "weekly",
        "2026-W48",
        {"metrics": None, "apps": ["jenkins"], "disabled_hours": {"jenkins": 12.5}},
    ).decode("utf-8")
    assert "12.5" in html
