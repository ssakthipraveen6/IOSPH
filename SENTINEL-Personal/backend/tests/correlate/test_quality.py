"""Plan 14 part C: verdict tuning, calibrated confidence, what may break next, missed incidents."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sentinel.correlate.engine import ProblemRow
from sentinel.correlate.missed import MissedDetectionRow, find_missed, record_missed
from sentinel.correlate.risks import (
    change_risks, expiry_risks, order_risks, runway_risks, single_point_risks,
)
from sentinel.correlate.settings import CorrelationSettings
from sentinel.correlate.tuning import (
    calibrated_confidence, calibration_table, reason_weight, tuning_report, verdict_rows,
)
from sentinel.db import Base
from sentinel.inventory.depmap import Link, build_dependency_map
from sentinel.itsm.models import Incident
from sentinel.itsm.servicenow import ServiceNow, _ref
from tests.discovery.test_discovery import _inv

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def _row(i: int, verdict: str, reasons: list[str], actual: str | None = None, pid: str | None = None) -> ProblemRow:
    return ProblemRow(
        id=pid or f"p{i}", status="resolved", root="jenkins/ctl", layer="app", confidence=0.7,
        candidates=[{"component_id": "jenkins/ctl", "score": 5, "reasons": reasons}],
        affected_components=["jenkins/ctl"], affected_apps=["app:jenkins"], at_risk_apps=[],
        started_at=NOW - timedelta(days=1, minutes=i), alerts=[], folded_alerts=1, verdict=verdict, actual_root=actual,
    )


def _db() -> Session:
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    return Session(eng)


def test_reason_strings_map_to_weights():
    assert reason_weight("depends_on") == "fan_out"
    assert reason_weight("started first") == "started_first"
    assert reason_weight("change CHG1 finished 4 min before") == "servicenow_change"
    assert reason_weight("host file change /etc/x (modified)") == "host_file_change"
    assert reason_weight("VIP slow while localhost probe normal (network/avi)") == "vip_vs_local"
    assert reason_weight("3 alerting apps sit on host h (3 of the 4 apps that use it); no alert of its own") == "shared_suspect"
    assert reason_weight("alert") is None


def test_tuning_needs_enough_verdicts_then_suggests_weights():
    cfg = CorrelationSettings()
    few = [_row(i, "confirmed", ["started first"]) for i in range(5)]
    rep = tuning_report(few, cfg)
    assert rep["enough"] is False and rep["yaml"] is None
    assert all(w["suggested"] is None for w in rep["weights"])

    # Changes are always right, "started first" alone is usually wrong.
    rows = [_row(i, "confirmed", ["started first", "change C finished 3 min before"]) for i in range(12)]
    rows += [_row(100 + i, "rejected", ["started first"], actual="shared/nas-emea") for i in range(10)]
    rep = tuning_report(rows, cfg)
    w = {x["name"]: x for x in rep["weights"]}
    assert rep["enough"] and rep["verdicts"] == 22 and rep["confirmed"] == 12
    assert w["servicenow_change"]["right"] == 12 and w["servicenow_change"]["wrong"] == 0
    assert w["servicenow_change"]["suggested"] > cfg.weights.servicenow_change
    # "started first" was on every problem, so it is exactly average and keeps its weight.
    assert w["started_first"]["suggested"] == cfg.weights.started_first
    assert rep["missed_roots"] == [{"item": "shared/nas-emea", "times": 10}]
    assert rep["yaml"].startswith("weights:\n") and "servicenow_change:" in rep["yaml"]


def test_calibrated_confidence_uses_measured_share():
    rows = [_row(i, "confirmed" if i % 4 else "rejected", ["started first"]) for i in range(24)]
    table = calibration_table(rows)
    assert table == {1: 0.75}
    assert calibrated_confidence(table, 1, 0.6) == 0.75
    assert calibrated_confidence(table, 2, 0.6) == 0.6  # no data for 2 reasons
    assert calibration_table(rows[:10]) is None
    assert calibrated_confidence(None, 1, 0.6) == 0.6


def test_verdict_rows_split_demo_and_real():
    with _db() as s:
        s.add_all([_row(1, "confirmed", []), _row(2, "rejected", [], pid="demo-prb-x"), _row(3, "confirmed", [], pid="open1")])
        s.get  # noqa: B018
        s.commit()
        assert {r.id for r in verdict_rows(s, NOW)} == {"p1", "open1"}
        assert {r.id for r in verdict_rows(s, NOW, demo=True)} == {"demo-prb-x"}


def _map():
    inv = _inv()
    links = [Link("avi:art-vs", "host:art-01", "routes_to", "avi", 1.0, NOW)]
    return inv, build_dependency_map(inv, links, now=NOW)


def test_risks_runway_expiry_change_and_single_points():
    inv, dm = _map()
    runway = runway_risks([
        {"metric": "disk_used_pct", "host": "art-01", "mount": "/data", "current_pct": 91.0, "slope_pct_per_day": 4.0,
         "hits_limit_at": (NOW + timedelta(hours=20)).isoformat()},
        {"metric": "disk_used_pct", "host": "art-01", "mount": "/logs", "current_pct": 50.0, "slope_pct_per_day": 1.0,
         "hits_limit_at": (NOW + timedelta(days=20)).isoformat()},
    ], dm, NOW)
    assert len(runway) == 1 and runway[0]["severity"] == "high" and runway[0]["apps"] == ["artifactory"]

    exp = expiry_risks([{"app": "jenkins", "product": "CloudBees", "days_left": 9}, {"app": "x", "product": "y", "days_left": 60}],
                       [{"host": "jnk-01", "app": "", "days_left": 2}], dm)
    assert [e["severity"] for e in exp] == ["medium", "high"] and exp[1]["apps"] == ["jenkins"]

    chg = SimpleNamespace(number="CHG9", ci="CI-NAS", short_description="filer firmware", planned_start=NOW + timedelta(hours=30), closed_at=None)
    done = SimpleNamespace(number="CHG8", ci="CI-NAS", short_description="", planned_start=NOW + timedelta(hours=2), closed_at=NOW)
    far = SimpleNamespace(number="CHG7", ci="CI-NAS", short_description="", planned_start=NOW + timedelta(days=5), closed_at=None)
    ch = change_risks([chg, done, far], inv, dm, NOW)
    assert [c["change"] for c in ch] == ["CHG9"] and "artifactory" in ch[0]["apps"]

    spof = single_point_risks(dm)
    assert any(r["item"] == "avi:art-vs" and r["apps"] == ["artifactory"] for r in spof)
    ordered = order_risks(runway + exp + ch + spof)
    assert ordered[0]["severity"] == "high"


def test_missed_incidents_without_a_problem_nearby():
    inv = _inv()
    with _db() as s:
        s.add(_row(1, None, [], pid="prb-near"))
        s.get(ProblemRow, "prb-near") or None
        s.commit()
        near_time = s.get(ProblemRow, "prb-near").started_at
        incs = [
            Incident("INC1", "a", "2", ci="CI-J", short_description="jenkins slow", opened_at=near_time + timedelta(minutes=10)),
            Incident("INC2", "b", "2", ci="CI-J", short_description="jenkins down", opened_at=near_time + timedelta(hours=5)),
            Incident("INC3", "c", "2", ci="CI-UNKNOWN", opened_at=near_time),
            Incident("INC4", "d", "2", ci="CI-NAS", short_description="filer", opened_at=near_time),
        ]
        rows = find_missed(s, incs, inv, NOW)
        assert sorted(r.incident for r in rows) == ["INC2", "INC4"]
        assert record_missed(s, rows) == 2
        assert record_missed(s, find_missed(s, incs, inv, NOW)) == 0
        assert s.get(MissedDetectionRow, "INC4").component == "shared/nas-emea"


def test_servicenow_incidents_filter_dates_and_read_opened_at():
    seen = {}

    class _Http:
        def request(self, method, url, params=None, **kw):
            seen.update(params or {})
            return SimpleNamespace(status_code=200, content=b"x", raise_for_status=lambda: None, json=lambda: {"result": [
                {"number": "INC1", "sys_id": "s", "state": "2", "cmdb_ci": {"link": "x", "value": "CI-J"},
                 "short_description": "d", "opened_at": "2026-12-05 10:00:00"}]})

    sn = ServiceNow("https://snow", "u", "p", http=_Http(), sleep_fn=lambda _s: None)
    out = sn.incidents(["CI-J"], NOW - timedelta(days=1), NOW)
    assert out[0].ci == "CI-J" and out[0].opened_at == datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
    assert "opened_atBETWEENjavascript:gs.dateGenerate('2026-12-04','12:00:00')" in seen["sysparm_query"]
    assert seen["sysparm_exclude_reference_link"] == "true"
    assert _ref("plain") == "plain" and _ref(None) == ""
