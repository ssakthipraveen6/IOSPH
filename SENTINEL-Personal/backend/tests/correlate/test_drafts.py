from datetime import datetime, timezone

from sentinel.approvals.requests import Request
from sentinel.correlate.drafts import draft_incidents, send_approved_incident_request
from sentinel.correlate.engine import Candidate, Problem
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component
from sentinel.itsm.models import Incident
from sentinel.itsm.servicenow import ItsmUnavailable


class FakeSnow:
    def __init__(self, open_inc: Incident | None = None, down: bool = False):
        self.open_inc = open_inc
        self.down = down
        self.created = []
        self.work_notes = []

    def open_incident_for(self, ci_id: str):
        if self.down:
            raise ItsmUnavailable("down")
        return self.open_inc

    def create_incident(self, draft):
        if self.down:
            raise ItsmUnavailable("down")
        inc = Incident(number=f"INC{len(self.created)+1}", sys_id=f"s{len(self.created)+1}", state="New", ci=draft.cmdb_ci)
        self.created.append((draft, inc))
        return inc

    def link(self, parent, child):
        pass

    def attach(self, incident, filename, png):
        pass

    def add_work_note(self, incident, text):
        self.work_notes.append((incident.number, text))


def _problem_and_inv():
    db = Component(id="db", kind="database", name="DB", owner_group="dba-team", snow_ci="CI-DB")
    inv = Inventory(
        apps={"jenkins": AppFile(app="jenkins", name="Jenkins", owner_group="devops", snow_ci="CI-JNK", components=[db])},
        components={"jenkins/db": db},
    )
    prob = Problem(
        id="prob-1",
        status="open",
        root="jenkins/db",
        layer="database",
        confidence=0.9,
        candidates=[Candidate("jenkins/db", 1.0, ["depends_on"])],
        affected_components=["jenkins/db"],
        affected_apps=["app:jenkins"],
        at_risk_apps=[],
        started_at=datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc),
        likely_change=None,
        alerts=["a1"],
        folded_alerts=1,
    )
    return prob, inv


def test_existing_open_incident_suggests_work_note():
    prob, inv = _problem_and_inv()
    internal, owner = draft_incidents(prob, inv, [], b"png")
    snow = FakeSnow(open_inc=Incident("INC999", "s999", "In Progress", "CI-DB"))
    req = Request(
        id="req-1",
        kind="incident",
        subject={"internal": internal.__dict__, "owner": owner.__dict__},
        priority=2,
        risk=None,
        requested_by="op",
        state="approved",
    )
    res = send_approved_incident_request(req, snow)
    assert res.state == "sent"
    assert len(snow.work_notes) == 1
    assert snow.work_notes[0][0] == "INC999"


def test_snow_down_keeps_request_and_sends_once_later():
    prob, inv = _problem_and_inv()
    internal, owner = draft_incidents(prob, inv, [], b"png")
    snow = FakeSnow(down=True)
    req = Request(
        id="req-1",
        kind="incident",
        subject={"internal": internal.__dict__, "owner": owner.__dict__},
        priority=2,
        risk=None,
        requested_by="op",
        state="approved",
    )
    res = send_approved_incident_request(req, snow)
    assert res.state == "approved"

    snow.down = False
    res2 = send_approved_incident_request(res, snow)
    assert res2.state == "sent"
    assert len(snow.created) == 2
