from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertRow
from sentinel.approvals.requests import RequestRow
from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.db import Base, make_engine
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import Incident
from sentinel.itsm.servicenow import ItsmUnavailable
from sentinel.jobs.incidents import send_incident, send_pending_incidents
from sentinel.worker import JobContext


class FakeSnow:
    def __init__(self, down: bool = False, open_inc: Incident | None = None):
        self.down = down
        self.open_inc = open_inc
        self.by_corr: dict[str, Incident] = {}
        self.created: list[tuple] = []
        self.links: list[tuple[str, str]] = []
        self.work_notes: list[tuple[str, str]] = []

    def open_incident_for(self, ci_id: str):
        if self.down:
            raise ItsmUnavailable("down")
        return self.open_inc

    def create_incident(self, draft):
        if self.down:
            raise ItsmUnavailable("down")
        if draft.correlation_id and draft.correlation_id in self.by_corr:
            return self.by_corr[draft.correlation_id]
        inc = Incident(
            number=f"INC{len(self.created) + 1:04d}",
            sys_id=f"sys-{len(self.created) + 1}",
            state="New",
            ci=draft.cmdb_ci,
            short_description=draft.short_description,
        )
        if draft.correlation_id:
            self.by_corr[draft.correlation_id] = inc
        self.created.append((draft, inc))
        return inc

    def link(self, parent: Incident, child: Incident):
        if self.down:
            raise ItsmUnavailable("down")
        self.links.append((parent.number, child.number))

    def attach(self, incident: Incident, filename: str, png: bytes):
        pass

    def add_work_note(self, incident: Incident, text: str):
        if self.down:
            raise ItsmUnavailable("down")
        self.work_notes.append((incident.number, text))


def _seed_approved_req(engine, req_id: str = "req-1") -> None:
    with Session(engine) as s:
        s.add(
            RequestRow(
                id=req_id,
                kind="incident",
                subject={
                    "problem_id": "prob-1",
                    "internal": {
                        "short_description": "Internal",
                        "description": "Desc",
                        "assignment_group": "sentinel-ops",
                        "cmdb_ci": "CI-1",
                        "priority": 2,
                    },
                    "owner": {
                        "short_description": "Owner",
                        "description": "Desc",
                        "assignment_group": "app-team",
                        "cmdb_ci": "CI-1",
                        "priority": 2,
                    },
                },
                priority=2,
                risk="normal",
                requested_by="correlate",
                state="approved",
            )
        )
        s.commit()


def test_send_incident_normal_down_and_retries(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'inc.db'}")
    Base.metadata.create_all(engine)
    _seed_approved_req(engine, "req-1")

    snow = FakeSnow(down=True)
    ctx = JobContext(
        settings=Settings(inventory_dir=tmp_path),
        inventory_store=InventoryStore(tmp_path),
        writer=MetricWriter([]),
        now=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
        engine=engine,
        snow=snow,
    )

    # Down -> queued, 0 incidents, stays approved
    assert send_incident("req-1", engine, snow, ctx.now) == "queued"
    with Session(engine) as s:
        row = s.get(RequestRow, "req-1")
        assert row.state == "approved"
        assert row.subject["send_attempts"] == 1
    assert len(snow.created) == 0

    # Comes back -> send_pending_incidents creates 2 incidents and 1 link, idempotent over 3 runs
    snow.down = False
    ctx.now = datetime(2026, 11, 29, 12, 5, tzinfo=timezone.utc)
    for _ in range(3):
        send_pending_incidents(ctx)

    assert len(snow.created) == 2
    assert len(snow.links) == 1
    with Session(engine) as s:
        assert s.get(RequestRow, "req-1").state == "sent"


def test_owner_open_incident_gets_work_note_and_10_failures_alert(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'inc2.db'}")
    Base.metadata.create_all(engine)
    _seed_approved_req(engine, "req-2")

    snow = FakeSnow(open_inc=Incident("INC999", "s999", "In Progress", "CI-1"))
    assert send_incident("req-2", engine, snow, datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)) == "sent"
    assert len(snow.created) == 1
    assert len(snow.work_notes) == 1

    # 10 failures raises alert
    _seed_approved_req(engine, "req-3")
    with Session(engine) as s:
        row = s.get(RequestRow, "req-3")
        row.subject = {**row.subject, "send_attempts": 10}
        s.commit()

    snow_down = FakeSnow(down=True)
    ctx = JobContext(
        settings=Settings(inventory_dir=tmp_path),
        inventory_store=InventoryStore(tmp_path),
        writer=MetricWriter([]),
        now=datetime(2026, 11, 29, 13, 0, tzinfo=timezone.utc),
        engine=engine,
        snow=snow_down,
    )
    send_pending_incidents(ctx)
    with Session(engine) as s:
        alerts = s.scalars(select(AlertRow)).all()
        assert any("ServiceNow unreachable" in a.rule_id or "ServiceNow unreachable" in a.component_id for a in alerts)
