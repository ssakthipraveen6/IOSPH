"""Regression tests for the bugs found in the 2026-11-29 UI validation."""
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertRow
from sentinel.approvals.requests import RequestRow
from sentinel.correlate.engine import ProblemRow
from sentinel.db import Base, make_engine
from sentinel.jobs.registry import _alerts, _correlate, _poll_packs
from sentinel.packs.base import app_down_rules
from tests.jobs.test_registry import FakeMetrics, _make_ctx


def _ctx_with_db(tmp_path):
    ctx, written = _make_ctx(tmp_path)
    engine = make_engine(f"sqlite:///{tmp_path / 'fix.db'}")
    Base.metadata.create_all(engine)
    ctx.engine = engine
    return ctx, written, engine


def _add_alert(engine, ctx, alert_id="al-1", comp="jenkins/controller-1"):
    with Session(engine) as s:
        s.add(AlertRow(id=alert_id, rule_id="r1", component_id=comp, started_at=ctx.now,
                       ended_at=None, severity="critical", last_value=0.0))
        s.commit()


def test_correlate_reuses_open_problem_instead_of_duplicating(tmp_path):
    ctx, _, engine = _ctx_with_db(tmp_path)
    _add_alert(engine, ctx)
    for minute in range(5):
        ctx.now = ctx.now + timedelta(minutes=1) if minute else ctx.now
        _correlate(ctx)
    with Session(engine) as s:
        problems = s.scalars(select(ProblemRow)).all()
        incidents = [r for r in s.scalars(select(RequestRow)).all() if r.kind == "incident"]
    assert len(problems) == 1
    assert len(incidents) == 1


def test_correlate_resolves_problem_when_alerts_clear(tmp_path):
    ctx, _, engine = _ctx_with_db(tmp_path)
    _add_alert(engine, ctx)
    _correlate(ctx)
    with Session(engine) as s:
        s.get(AlertRow, "al-1").ended_at = ctx.now
        s.commit()
    _correlate(ctx)
    with Session(engine) as s:
        assert [p.status for p in s.scalars(select(ProblemRow)).all()] == ["resolved"]


def test_every_app_gets_a_scoped_down_rule(tmp_path):
    ctx, _ = _make_ctx(tmp_path)
    app = ctx.inventory_store.current.apps["jenkins"]
    rules = {r.id: r for r in app_down_rules(app, [])}
    assert rules["jenkins_api_down"].query == 'min(pack_up{sentinel_app="jenkins"})'
    assert rules["jenkins_url_down"].query == 'max(url_up{sentinel_app="jenkins"})'
    assert all(r.severity == "critical" and r.scope == {"app": "jenkins"} for r in rules.values())


def test_down_rule_does_not_fire_from_another_apps_series(tmp_path):
    class OtherAppDown(FakeMetrics):
        def instant(self, expr):
            from sentinel.stores.metrics import Sample
            # Only another app's pack is down; a scoped query for jenkins returns nothing.
            if 'sentinel_app="jenkins"' in expr:
                return []
            return [Sample({"sentinel_app": "otkr"}, 0.0, ctx.now, "pack_up")]

    ctx, _, engine = _ctx_with_db(tmp_path)
    ctx.metrics = OtherAppDown()
    for minute in range(6):
        ctx.now = ctx.now + timedelta(minutes=1)
        _alerts(ctx)
    with Session(engine) as s:
        fired = [a.rule_id for a in s.scalars(select(AlertRow)).all()]
    assert "jenkins_api_down" not in fired


def test_failed_pack_poll_records_pack_up_zero(tmp_path, monkeypatch):
    import sentinel.jobs.registry as reg

    ctx, written = _make_ctx(tmp_path)
    # The secret reads fine, the API call fails: an outage, so pack_up = 0.
    # (A secret that cannot be read is "not set up", see test_e2e_fixes_1206.)
    monkeypatch.setattr(reg, "get_secret", lambda _n: "user:token")

    def boom(_req):
        raise RuntimeError("connection reset by peer")

    ctx.http_factory = lambda: httpx.Client(transport=httpx.MockTransport(boom))
    _poll_packs(ctx)
    ups = [s for s in written if s.name == "pack_up" and s.labels.get("sentinel_app") == "jenkins"]
    assert ups and all(s.value == 0.0 for s in ups)


def test_log_rule_counts_matching_lines():
    from datetime import datetime, timezone

    from sentinel.alerts.engine import AlertEngine
    from sentinel.alerts.rules import AlertRule

    seen = []

    class FakeLogs:
        def search(self, q):
            seen.append(q)
            return [object()] * 7

    rule = AlertRule(id="log-1", name="timeouts", kind="log", query="timeout", op=">", threshold=5,
                     for_s=0, severity="warning", scope={"app": "jenkins"})
    eng = AlertEngine([rule], FakeMetrics())
    eng.log_store = FakeLogs()
    eng.tick(datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc))
    assert [a.rule_id for a in eng.firing_alerts()] == ["log-1"]
    assert seen[0].text == "timeout" and seen[0].app == "jenkins"
