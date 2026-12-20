"""Shared infra attribution: which incidents on shared items hit our DevOps tools."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

from sentinel.itsm.models import Incident, priority_label
from sentinel.sharedinfra import MATCH_WINDOW, attribute, summarise

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
START = NOW - timedelta(days=90)
SHARED = {
    "nas-emea": NS(name="NAS Filer EMEA", snow_ci="CI-NAS-EMEA"),
    "corp-sso": NS(name="Corporate SSO", snow_ci="CI-IAM-SSO"),
}
APPS = {"jenkins", "artifactory", "bitbucket"}
USING = {"nas-emea": {"jenkins", "artifactory"}, "corp-sso": {"jenkins", "artifactory", "bitbucket"}}
TOOL_CIS = {"CI-JENKINS-PROD": "jenkins", "CI-ART-PROD": "artifactory", "CI-BB-PROD": "bitbucket"}


def _problem(pid, root, started, apps, status="resolved", alerts=(), verdict=None, actual_root=None, layer="storage"):
    return NS(id=pid, root=root, started_at=started, affected_apps=list(apps), status=status, alerts=list(alerts),
              verdict=verdict, actual_root=actual_root, layer=layer, likely_change=None)


def _alert(aid, comp, started, ended=None):
    return NS(id=aid, component_id=comp, started_at=started, ended_at=ended)


def _inc(number, ci, opened, *, sys_id=None, priority="2 - High", resolved=None, parent="", state="2", what="x"):
    return Incident(number=number, sys_id=sys_id or number.lower(), state=state, ci=ci, short_description=what,
                    opened_at=opened, priority=priority, resolved_at=resolved, parent_sys_id=parent)


def _run(problems=(), alerts=(), incidents=(), our=None):
    return attribute(shared=SHARED, known_apps=APPS, apps_using=USING, tool_cis=TOOL_CIS, problems=problems,
                     alerts=alerts, incidents=incidents, our_inc_by_problem=our or {}, start=START, now=NOW)


def test_priority_label():
    assert priority_label("1 - Critical") == "P1"
    assert priority_label(2) == "P2"
    assert priority_label("") == "" and priority_label(None) == "" and priority_label("High") == ""


def test_sentinel_problem_on_shared_root_counts_with_alert_duration():
    t0 = NOW - timedelta(days=3)
    a = _alert("a1", "jenkins/controller", t0, t0 + timedelta(minutes=95))
    rows = _run([_problem("p1", "shared/nas-emea", t0, ["jenkins", "artifactory"], alerts=["a1"])], [a], our={"p1": "INC100"})
    assert len(rows) == 1
    r = rows[0]
    assert r.shared_id == "nas-emea" and r.found_by == ["sentinel"] and r.our_inc == "INC100"
    assert r.tools == {"jenkins", "artifactory"} and r.minutes(NOW) == 95 and r.status == "resolved"
    assert r.priority == "P1"  # SENTINEL's rule: more than one app hit


def test_problem_priority_from_sentinels_incident_request():
    t0 = NOW - timedelta(days=3)
    rows = attribute(shared=SHARED, known_apps=APPS, apps_using=USING, tool_cis=TOOL_CIS,
                     problems=[_problem("p1", "shared/nas-emea", t0, ["jenkins", "artifactory"]),
                               _problem("p2", "shared/corp-sso", t0, ["bitbucket"])],
                     alerts=[], incidents=[], our_inc_by_problem={}, start=START, now=NOW, priority_by_problem={"p1": 2})
    assert {r.problem_id: r.priority for r in rows} == {"p1": "P2", "p2": "P2"}


def test_problem_rooted_on_our_component_or_rejected_root_is_not_shared():
    t0 = NOW - timedelta(days=1)
    rows = _run([
        _problem("p1", "jenkins/controller", t0, ["jenkins"]),
        _problem("p2", "shared/nas-emea", t0, ["jenkins"], verdict="rejected", actual_root="jenkins/db"),
        _problem("p3", "shared/nas-emea", t0, ["some-other-team-app"]),  # hit none of our apps
    ])
    assert rows == []


def test_rejected_root_moved_to_a_shared_item_counts_under_that_item():
    t0 = NOW - timedelta(days=1)
    rows = _run([_problem("p1", "jenkins/controller", t0, ["jenkins"], verdict="rejected", actual_root="shared/corp-sso")])
    assert [r.shared_id for r in rows] == ["corp-sso"]


def test_owner_incident_counts_only_when_one_of_our_apps_had_an_issue_at_that_time():
    t0 = NOW - timedelta(days=10)
    hit = _inc("INC200", "CI-NAS-EMEA", t0, resolved=t0 + timedelta(minutes=140), priority="1 - Critical")
    quiet = _inc("INC201", "CI-NAS-EMEA", t0 - timedelta(days=5), resolved=t0 - timedelta(days=5) + timedelta(minutes=30))
    alert = _alert("a1", "artifactory/api", t0 + timedelta(minutes=20), t0 + timedelta(minutes=90))
    far_alert = _alert("a2", "bitbucket/web", t0 - timedelta(days=5))  # bitbucket does not use the NAS
    rows = _run(alerts=[alert, far_alert], incidents=[hit, quiet])
    assert [r.owner_inc for r in rows] == ["INC200"]
    r = rows[0]
    assert r.found_by == ["owner_inc"] and r.tools == {"artifactory"} and r.priority == "P1" and r.minutes(NOW) == 140


def test_linked_incidents_count_and_name_our_inc():
    t0 = NOW - timedelta(days=2)
    theirs = _inc("INC300", "CI-IAM-SSO", t0, sys_id="s300")
    ours = _inc("INC301", "CI-BB-PROD", t0 + timedelta(minutes=5), sys_id="s301", parent="")
    child = _inc("INC302", "CI-JENKINS-PROD", t0 + timedelta(minutes=6), sys_id="s302", parent="s300")
    rows = _run(incidents=[theirs, ours, child])
    assert len(rows) == 1
    r = rows[0]
    assert r.owner_inc == "INC300" and r.our_inc == "INC302"
    assert r.found_by == ["linked", "owner_inc"]  # bitbucket's own incident overlaps too
    assert r.tools == {"jenkins", "bitbucket"} and r.status == "open"


def test_problem_and_owner_incident_on_same_item_are_one_incident():
    t0 = NOW - timedelta(days=4)
    a = _alert("a1", "jenkins/controller", t0, t0 + timedelta(minutes=50))
    prob = _problem("p1", "shared/nas-emea", t0, ["jenkins"], alerts=["a1"])
    inc = _inc("INC400", "CI-NAS-EMEA", t0 + MATCH_WINDOW - timedelta(minutes=1), priority="1 - Critical",
               resolved=t0 + timedelta(hours=3), what="NAS controller failover")
    rows = _run([prob], [a], [inc], our={"p1": "INC399"})
    assert len(rows) == 1
    r = rows[0]
    assert r.found_by == ["sentinel", "owner_inc"] and r.owner_inc == "INC400" and r.our_inc == "INC399"
    assert r.priority == "P1" and r.what == "NAS controller failover"
    assert r.ended_at == t0 + timedelta(hours=3)


def test_window_and_summary():
    t0 = NOW - timedelta(days=5)
    old = _problem("old", "shared/nas-emea", NOW - timedelta(days=200), ["jenkins"])
    p = _problem("p1", "shared/nas-emea", t0, ["jenkins"], status="open")
    rows = _run([old, p])
    assert [r.problem_id for r in rows] == ["p1"]
    s = summarise(rows, ["nas-emea", "corp-sso"], NOW)
    assert s["nas-emea"]["incidents"] == 1 and s["nas-emea"]["minutes"] == 5 * 1440 and s["nas-emea"]["tools"] == ["jenkins"]
    assert s["corp-sso"] == {"incidents": 0, "p1": 0, "p2": 0, "minutes": 0, "tools": [], "last_at": None}


def test_resolved_state_without_resolved_time_is_not_counted_as_still_open():
    t0 = NOW - timedelta(days=1)
    inc = _inc("INC500", "CI-NAS-EMEA", t0, state="7")
    rows = _run(alerts=[_alert("a1", "jenkins/x", t0)], incidents=[inc])
    assert rows[0].status == "resolved" and rows[0].minutes(NOW) == 0


def test_affected_apps_stored_as_map_node_ids_are_understood():
    t0 = NOW - timedelta(days=1)
    rows = _run([_problem("p1", "shared/nas-emea", t0, ["app:jenkins", "app:not-ours"])])
    assert rows[0].tools == {"jenkins"}
