"""Final plan F4: the app map's narrower SQL (maintenance and anomalies filtered in SQL, live view
reads open problems only, closed problems' alerts in one query). The expected values below were
checked equal to the code before the change on the same rows."""
from datetime import datetime, timedelta, timezone
from sentinel.alerts.engine import AlertRow
from sentinel.api import app_map
from sentinel.correlate.engine import ProblemRow
from sentinel.maintenance import MaintenanceWindowRow
from sentinel.predict.store import AnomalyRow
from tests.api.test_env_toggle import _app

def _anom(i: str, app: str, started, ended, entity: str):
    return AnomalyRow(id=i, app=app, signal="s", family="f", entity_kind="component", entity=entity,
                      detector="d", started=started, last_seen=started, ended=ended, peak_score=1.0)


def _seed(s, now):
    h = timedelta(hours=1)
    s.add_all([
        AlertRow(id="a-old-end", rule_id="r", component_id="jenkins/url", started_at=now - 5 * h,
                 ended_at=now - 4 * h, severity="critical", last_value=1.0),
        AlertRow(id="a-late-end", rule_id="r", component_id="jenkins/url", started_at=now - 5 * h,
                 ended_at=now - h / 2, severity="critical", last_value=1.0),
        AlertRow(id="a-open", rule_id="r", component_id="bitbucket/api", started_at=now - 2 * h,
                 ended_at=None, severity="critical", last_value=1.0),
        ProblemRow(id="p-open", status="open", root="bitbucket/api", layer="app", confidence=0.9,
                   started_at=now - 2 * h, affected_apps=["bitbucket"], alerts=["a-open"], folded_alerts=0),
        ProblemRow(id="p-closed-early", status="closed", root="jenkins/url", layer="edge", confidence=0.9,
                   started_at=now - 5 * h, affected_apps=["jenkins"], alerts=["a-old-end"], folded_alerts=0),
        ProblemRow(id="p-closed-late", status="closed", root="jenkins/db", layer="db", confidence=0.9,
                   started_at=now - 5 * h, affected_apps=["app:jenkins"], alerts=["a-late-end", "missing"],
                   folded_alerts=0),
        ProblemRow(id="p-future", status="open", root="jenkins/api", layer="app", confidence=0.9,
                   started_at=now + h, affected_apps=["jenkins"], alerts=[], folded_alerts=0),
        _anom("an-1", "jenkins", now - 3 * h, None, "jenkins/api"),
        _anom("an-2", "jenkins", now - 9 * h, now - 7 * h, "jenkins/db"),
        _anom("an-3", "bitbucket", now - 3 * h, None, "bitbucket/api"),
        MaintenanceWindowRow(id="mw-now", scope={"component": "jenkins/url"}, start=now - 2 * h,
                             end=now + h, reason="x", created_by="a"),
        MaintenanceWindowRow(id="mw-past", scope={"app": "jenkins"}, start=now - 30 * h,
                             end=now - 26 * h, reason="x", created_by="a"),
        MaintenanceWindowRow(id="mw-open", scope={"component": "jenkins/db"}, start=now - 7 * h,
                             end=None, reason="x", created_by="a"),
        MaintenanceWindowRow(id="mw-future", scope={"app": "jenkins"}, start=now + 2 * h,
                             end=now + 3 * h, reason="x", created_by="a"),
    ])
    s.commit()


def test_overlays_for_live_and_past_views(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    inv = app.state.inventory_store.current
    with app.state.session_factory() as s:
        _seed(s, now)

        def ov(app_id, hours):
            return app_map._collect_overlays(inv, {}, s, app_id, now - timedelta(hours=hours), historical=hours > 0)

        live = ov("jenkins", 0)
        # Live: only the open problem; the closed ones are not shown; anomaly of this app only.
        assert live["app:jenkins"] == {"maintenance": True, "anomaly": True}
        assert live["jenkins/url"] == {"maintenance": True}
        assert live["jenkins/db"] == {"maintenance": True}  # open-ended window
        assert live["jenkins/api"] == {"anomaly": True}
        assert live["bitbucket/api"]["problem"]["id"] == "p-open"
        assert "p-future" not in str(live) and "an-3" not in str(live)

        bb = ov("bitbucket", 0)
        assert bb["app:bitbucket"] == {"anomaly": True, "problem": {"id": "p-open", "role": "affected"}}

        # 1 h ago: the problem whose alert ended 30 min ago was still active; the one whose
        # alert ended 4 h ago was not.
        past = ov("jenkins", 1)
        assert past["app:jenkins"]["problem"] == {"id": "p-closed-late", "role": "affected"}
        assert past["jenkins/db"]["problem"]["role"] == "root"
        assert "p-closed-early" not in str(past)

        # 6 h ago: only the open-ended window had started.
        assert ov("jenkins", 6) == {"app:jenkins": {"maintenance": True}, "jenkins/db": {"maintenance": True}}
        # 27 h ago: the app-wide window that ended 26 h ago covers every component.
        old = ov("jenkins", 27)
        assert old["app:jenkins"] == {"maintenance": True} and old["jenkins/url"] == {"maintenance": True}
        assert ov("bitbucket", 27) == {}


def test_closed_problem_alerts_loaded_in_one_query(tmp_path, monkeypatch):
    from sqlalchemy import event

    app = _app(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    inv = app.state.inventory_store.current
    with app.state.session_factory() as s:
        for i in range(12):
            s.add(AlertRow(id=f"x{i}", rule_id="r", component_id="jenkins/url", started_at=now - timedelta(hours=3),
                           ended_at=now - timedelta(minutes=10), severity="critical", last_value=1.0))
            s.add(ProblemRow(id=f"pc{i}", status="closed", root="jenkins/url", layer="edge", confidence=0.5,
                             started_at=now - timedelta(hours=3), affected_apps=["jenkins"], alerts=[f"x{i}"],
                             folded_alerts=0))
        s.commit()
        seen: list[str] = []
        engine = s.get_bind()
        listener = lambda conn, cur, stmt, params, ctx, many: seen.append(stmt)  # noqa: E731
        event.listen(engine, "before_cursor_execute", listener)
        try:
            app_map._collect_overlays(inv, {}, s, "jenkins", now - timedelta(hours=1), historical=True)
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        assert sum(1 for q in seen if "FROM alerts" in q and "alerts.id IN" in q) == 1
