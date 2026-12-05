from datetime import datetime, timedelta, timezone

from sentinel.alerts.engine import Alert
from sentinel.correlate.engine import correlate
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component
from sentinel.itsm.models import Change


def make_graph():
    db = Component(id="db", kind="database", name="DB", owner_group="dba", snow_ci="CI-DB")
    c1 = Component(id="controller-1", kind="server", name="C1", owner_group="dev", depends_on=["jenkins/db"])
    other = Component(id="web", kind="url", name="Web", owner_group="dev")
    inv = Inventory(
        apps={"jenkins": AppFile(app="jenkins", name="Jenkins", owner_group="dev", snow_ci="CI-JNK", components=[db, c1, other])},
        components={"jenkins/db": db, "jenkins/controller-1": c1, "jenkins/web": other},
    )
    return DependencyGraph(inv), inv


def alert(cid: str, at: datetime, aid: str = "a1") -> Alert:
    return Alert(id=aid, rule_id="r1", component_id=cid, started_at=at, ended_at=None, severity="critical")


def test_db_and_dependants_become_one_problem_with_db_root():
    graph, inv = make_graph()
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    problems = correlate([alert("jenkins/db", t0, "a1"), alert("jenkins/controller-1", t0 + timedelta(minutes=2), "a2")], graph, [], t0 + timedelta(minutes=3), inventory=inv)
    assert len(problems) == 1
    assert problems[0].root == "jenkins/db"
    assert "app:jenkins" in problems[0].affected_apps


def test_unrelated_alerts_stay_separate():
    graph, inv = make_graph()
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    problems = correlate([alert("jenkins/db", t0, "a1"), alert("jenkins/web", t0 + timedelta(minutes=1), "a2")], graph, [], t0, inventory=inv)
    assert len(problems) == 2


def test_recent_change_attached():
    graph, inv = make_graph()
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    chg = Change("CHG123", "CI-DB", "DB patch", "Closed", t0 - timedelta(hours=1), t0 - timedelta(minutes=20), closed_at=t0 - timedelta(minutes=20))
    problems = correlate([alert("jenkins/db", t0, "a1")], graph, [chg], t0, inventory=inv)
    assert problems[0].likely_change == "CHG123"


def test_refiring_does_not_create_second_problem():
    graph, inv = make_graph()
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    p1 = correlate([alert("jenkins/db", t0, "a1")], graph, [], t0, inventory=inv)
    p2 = correlate([alert("jenkins/db", t0, "a1"), alert("jenkins/controller-1", t0 + timedelta(minutes=1), "a2")], graph, [], t0 + timedelta(minutes=2), inventory=inv, existing=p1)
    assert len(p2) == 1
    assert p2[0].id == p1[0].id
