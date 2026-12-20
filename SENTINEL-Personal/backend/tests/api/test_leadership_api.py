"""Leadership view APIs: /api/shared-infra and /api/leadership on the example inventory."""
from datetime import datetime, timedelta, timezone

from sentinel.alerts.engine import AlertRow
from sentinel.approvals.requests import RequestRow
from sentinel.correlate.engine import ProblemRow
from sentinel.itsm.models import ChangeRow, Incident
from sentinel.security.scan import CveFindingRow
from tests.api.test_env_toggle import PROD, _app
from tests.api.test_validation2_fixes import _auth_client


class FakeSnow:
    def __init__(self, incidents, fail=False):
        self._incidents = incidents
        self.fail = fail
        self.calls = []

    def incidents(self, cis, start, end):
        self.calls.append((sorted(cis), start, end))
        if self.fail:
            raise RuntimeError("ServiceNow down")
        return [i for i in self._incidents if i.ci in cis and start <= i.opened_at <= end]


def _problem(pid, root, started, apps, alerts=(), status="resolved", likely_change=None):
    return ProblemRow(id=pid, status=status, root=root, layer="storage", confidence=0.9, candidates=[],
                      affected_components=[], affected_apps=list(apps), at_risk_apps=[], started_at=started,
                      likely_change=likely_change, alerts=list(alerts), folded_alerts=1)


def _seed(app, now):
    t1 = now - timedelta(days=3)
    t2 = now - timedelta(days=8)
    with app.state.session_factory() as s:
        s.add_all([
            AlertRow(id="a1", rule_id="r", component_id="jenkins/controller-1", started_at=t1, ended_at=t1 + timedelta(minutes=95),
                     severity="critical", acknowledged_at=t1 + timedelta(minutes=10)),
            AlertRow(id="a2", rule_id="r", component_id="jenkins/controller-1", started_at=t2, ended_at=t2 + timedelta(minutes=40),
                     severity="critical", acknowledged_at=t2 + timedelta(minutes=4)),
            # The correlate engine stores dependency-map ids ("app:<id>").
            _problem("prb-nas", "shared/nas-emea", t1, ["app:jenkins", "app:artifactory"], alerts=["a1"]),
            _problem("prb-own", "jenkins/controller-1", t2, ["jenkins"], alerts=["a2"], likely_change="CHG1"),
            RequestRow(id="req1", kind="incident", subject={"problem_id": "prb-nas", "incident_number": "INC0100"},
                       requested_by="sentinel", state="sent", approvals=[], created_at=t1),
            ChangeRow(number="CHG1", ci="CI-JNK-CTL-01", short_description="Patch", state="closed",
                      planned_start=t2 - timedelta(hours=2), actual_start=t2 - timedelta(hours=1), closed_at=t2),
            ChangeRow(number="CHG2", ci="CI-JNK-CTL-01", short_description="Tidy", state="closed",
                      planned_start=now - timedelta(days=20), actual_start=now - timedelta(days=20), closed_at=now - timedelta(days=20)),
            CveFindingRow(id="c1", host="jnk-ctl-01", app="jenkins", package="openssl", installed="1", fixed="2", cve="CVE-1",
                          severity="CRITICAL", first_seen=now - timedelta(days=40), last_seen=now),
            CveFindingRow(id="c2", host="jnk-ctl-01", app="jenkins", package="git", installed="1", fixed="2", cve="CVE-2",
                          severity="HIGH", first_seen=now - timedelta(days=5), last_seen=now),
        ])
        s.commit()


def _incidents(now):
    t1 = now - timedelta(days=3)
    return [
        # The storage team's incident for the same NAS problem: merged with prb-nas.
        Incident(number="INC0200", sys_id="s200", state="6", ci="CI-NAS-EMEA", short_description="NAS latency high",
                 opened_at=t1 + timedelta(minutes=12), priority="1 - Critical", resolved_at=t1 + timedelta(minutes=120)),
        # An LDAP incident while Jenkins (which uses corp-ldap) had an alert: counted from ServiceNow alone.
        Incident(number="INC0300", sys_id="s300", state="2", ci="CI-IAM-LDAP", short_description="LDAP binds failing",
                 opened_at=now - timedelta(days=8, minutes=-5), priority="2 - High"),
        # Our own P1 on Jenkins this period and a P2 last period.
        Incident(number="INC0400", sys_id="s400", state="6", ci="CI-JENKINS-PROD", short_description="Builds failing",
                 opened_at=now - timedelta(days=8), priority="1 - Critical", resolved_at=now - timedelta(days=8) + timedelta(minutes=60)),
        Incident(number="INC0500", sys_id="s500", state="7", ci="CI-JENKINS-PROD", short_description="Old",
                 opened_at=now - timedelta(days=45), priority="2 - High"),
    ]


def test_shared_infra_counts_incidents_per_item_with_details(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    _seed(app, now)
    app.state.servicenow = FakeSnow(_incidents(now))
    body = _auth_client(app).get("/api/shared-infra?days=30", headers=PROD).json()

    assert body["sources"]["servicenow"] == "ok" and body["days"] == 30
    by_id = {i["id"]: i for i in body["items"]}
    nas = by_id["nas-emea"]
    assert nas["owner_group"] == "storage" and nas["level"] == "L1" and "jenkins" in nas["apps_using"]
    assert nas["incidents"] == 1 and nas["p1"] == 1 and nas["minutes"] == 120
    assert nas["tools"] == ["artifactory", "jenkins"]
    assert by_id["corp-ldap"]["incidents"] == 1 and by_id["corp-ldap"]["level"] == "L0"
    # SSO had no incident, and Jenkins does not use SSO anyway.
    assert by_id["corp-sso"]["incidents"] == 0 and "jenkins" not in by_id["corp-sso"]["apps_using"]
    assert by_id["pg-core"]["incidents"] == 0

    log = {r["owner_inc"]: r for r in body["incidents"]}
    assert set(log) == {"INC0200", "INC0300"}
    nas_row = log["INC0200"]
    assert nas_row["our_inc"] == "INC0100" and nas_row["problem_id"] == "prb-nas"
    assert nas_row["found_by"] == ["sentinel", "owner_inc"] and nas_row["priority"] == "P1"
    assert log["INC0300"]["found_by"] == ["owner_inc"] and log["INC0300"]["status"] == "open"
    assert body["totals"]["incidents"] == 2 and body["totals"]["p1"] == 1
    assert body["items"][0]["minutes"] >= body["items"][-1]["minutes"]  # most minutes lost first


def test_shared_infra_without_servicenow_still_shows_sentinel_problems(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    _seed(app, now)
    body = _auth_client(app).get("/api/shared-infra", headers=PROD).json()
    assert body["sources"]["servicenow"] == "not_configured" and body["days"] == 90
    assert [r["problem_id"] for r in body["incidents"]] == ["prb-nas"]
    assert body["incidents"][0]["minutes"] == 95 and body["incidents"][0]["found_by"] == ["sentinel"]


def test_shared_infra_servicenow_down_is_reported_not_fatal(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    _seed(app, now)
    app.state.servicenow = FakeSnow([], fail=True)
    r = _auth_client(app).get("/api/shared-infra?days=30", headers=PROD)
    assert r.status_code == 200 and r.json()["sources"]["servicenow"] == "unavailable"
    assert len(r.json()["incidents"]) == 1


def test_shared_infra_rejects_bad_window(tmp_path, monkeypatch):
    c = _auth_client(_app(tmp_path, monkeypatch))
    assert c.get("/api/shared-infra?days=0", headers=PROD).status_code == 422
    assert c.get("/api/shared-infra?days=400", headers=PROD).status_code == 422


def test_leadership_summary(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    _seed(app, now)
    app.state.servicenow = FakeSnow(_incidents(now))
    dr = tmp_path / "inv"
    dr.mkdir()
    (dr / "dr-tests.yaml").write_text(
        "tests:\n"
        f"  - {{app: jenkins, date: {(now - timedelta(days=60)).date().isoformat()}, rto_target_min: 240, rto_actual_min: 190}}\n"
        f"  - {{app: bitbucket, date: {(now - timedelta(days=400)).date().isoformat()}}}\n",
        encoding="utf-8",
    )
    app.state.inventory_store.extra_dirs.append(dr)
    body = _auth_client(app).get("/api/leadership?days=30", headers=PROD).json()

    assert body["incidents"]["p1"] == 1 and body["incidents"]["p2"] == 0 and body["incidents"]["prev_p2"] == 1
    assert body["response"]["mttr_minutes"] == 60.0 and body["response"]["mttr_source"] == "servicenow"
    assert body["response"]["mtta_minutes"] == 7.0
    assert body["causes"]["shared"] == {"problems": 1, "minutes": 95}
    assert body["causes"]["change"] == {"problems": 1, "minutes": 40}
    assert body["changes"]["total"] == 2 and body["changes"]["caused_problem"] == 1 and body["changes"]["failure_pct"] == 50.0
    dr_by_app = {r["app"]: r for r in body["dr"]["apps"]}
    assert dr_by_app["jenkins"]["ok"] is True and dr_by_app["bitbucket"]["ok"] is False
    assert "older than 180" in dr_by_app["bitbucket"]["reason"]
    assert dr_by_app["sonarqube"]["reason"].startswith("never tested")
    assert body["security"]["critical_past_sla"] == 1 and body["security"]["high_past_sla"] == 0
    assert body["shared_infra"]["incidents"] == 2
    assert body["availability"]["state"] in ("ok", "no_data")


def test_leadership_without_data_says_why(tmp_path, monkeypatch):
    body = _auth_client(_app(tmp_path, monkeypatch)).get("/api/leadership", headers=PROD).json()
    assert body["incidents"]["state"] == "no_data" and body["sources"]["servicenow"] == "not_configured"
    assert body["dr"]["state"] == "no_data" and body["dr"]["reason"] == "No inventory/dr-tests.yaml yet"
    assert body["changes"]["failure_pct"] is None and body["security"]["state"] == "no_data"
    assert body["response"]["mttd_minutes"] is None and body["response"]["mttd_reason"]


def test_bad_dr_tests_file_is_reported(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    dr = tmp_path / "inv"
    dr.mkdir()
    (dr / "dr-tests.yaml").write_text("tests:\n  - {app: jenkins, date: not-a-date}\n", encoding="utf-8")
    app.state.inventory_store.extra_dirs.append(dr)
    body = _auth_client(app).get("/api/leadership", headers=PROD).json()
    assert body["dr"]["state"] == "no_data" and "date" in body["dr"]["reason"]


def test_leadership_view_switch_closes_both_apis(tmp_path, monkeypatch):
    from sentinel.api.view_gate import views_for_path

    assert views_for_path("/api/leadership") == ("leadership",)
    assert views_for_path("/api/shared-infra") == ("leadership",)
