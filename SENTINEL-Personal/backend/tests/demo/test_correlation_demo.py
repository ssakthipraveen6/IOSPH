"""stg_demo sample data for correlation, the dependency map and drift (plan section C6b)."""
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertRow
from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.correlate.engine import ProblemRow
from sentinel.db import make_engine
from sentinel.demo.correlation_seed import PROBLEM_IDS
from sentinel.demo.seed import seed_demo
from sentinel.main import create_app

ROOT = Path(__file__).parents[3]
HDR = {"X-Sentinel-Env": "stg_demo"}


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name="Demo Admin", email="", groups=["sentinel-admins"])


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    db = tmp_path_factory.mktemp("corr") / "demo.db"
    settings = Settings(
        environment="staging",
        environments=["prod", "staging"],
        demo_env=True,
        inventory_dir=ROOT / "fixtures/inventory-example",
        demo_inventory_dir=ROOT / "fixtures/inventory-demo",
        database_url=f"sqlite:///{db}",
        ui_dist_dir=db.parent / "no-ui",
        api_metrics_push=False,
        _env_file=None,
    )
    seed_demo(settings, reset=True)
    c = TestClient(create_app(settings=settings, directory=_FakeDir()))
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    return c, settings


def test_map_has_every_node_kind_and_auto_shared_items(demo):
    c, _ = demo
    body = c.get("/api/inventory/map", headers=HDR).json()
    kinds = {n["kind"] for n in body["nodes"]}
    assert {"app", "component", "group", "host", "avi", "nas", "shared"} <= kinds
    ids = {n["id"] for n in body["nodes"]}
    assert "avi:demo-jenkins-vs" in ids and "nas:/vol/demo_jenkins" in ids
    mounts = {ln["source"] for ln in body["links"] if ln["kind"] == "mounts"}
    assert {"yaml", "probe"} <= mounts  # mounted_by and the probe nas_paths rule
    routes = [ln for ln in body["links"] if ln["kind"] == "routes_to"]
    # The member reported by IP is resolved to its host name.
    assert any(ln["to"] == "host:demo-jnk-ctl-02" for ln in routes)


def test_drift_shows_every_kind_stg_demo_can_show(demo):
    c, _ = demo
    findings = c.get("/api/inventory/drift", headers=HDR).json()["findings"]
    kinds = {f["kind"] for f in findings}
    assert {
        "avi_member_not_in_inventory", "avi_member_other_app", "avi_vs_no_members",
        "agent_silent", "agent_never_reported", "stale_link", "auto_shared",
    } <= kinds


def test_demo_problems_come_from_the_engine(demo):
    c, settings = demo
    problems = {p["id"]: p for p in c.get("/api/problems", headers=HDR).json()["problems"]}
    for pid in ("demo-prb-nas", "demo-prb-change", "demo-prb-vip", "demo-prb-host", "demo-prb-ldap"):
        assert pid in problems, pid
    with Session(make_engine(settings.database_url)) as s:
        rows = {r.id: r for r in s.scalars(select(ProblemRow).where(ProblemRow.id.in_(PROBLEM_IDS)))}
        alert_ids = set(s.scalars(select(AlertRow.id)).all())
    for row in rows.values():
        scores = [cand["score"] for cand in row.candidates]
        assert len(scores) >= 2 and scores == sorted(scores, reverse=True), row.id
        assert set(row.alerts) <= alert_ids, row.id
    nas = rows["demo-prb-nas"]
    assert nas.root == "shared/demo-nas-emea" and nas.layer == "storage"
    assert nas.affected_apps == ["app:demo-artifactory", "app:demo-jenkins"]
    assert nas.at_risk_apps == ["app:demo-bitbucket"]
    chg = rows["demo-prb-change"]
    assert chg.likely_change == "DEMO-CHG-104"
    assert any("finished 6 min before" in r for r in chg.candidates[0]["reasons"])
    assert rows["demo-prb-vip"].layer == "edge" and rows["demo-prb-vip"].verdict == "confirmed"
    assert rows["demo-prb-host"].root == "host:demo-sq-app-05" and rows["demo-prb-host"].verdict == "rejected"
    ldap = rows["demo-prb-ldap"]
    assert ldap.folded_alerts == 7 and len(ldap.affected_apps) == 3


def test_correlation_view_for_the_nas_problem(demo):
    c, _ = demo
    r = c.get("/api/correlation/demo-prb-nas", headers=HDR)
    assert r.status_code == 200
    body = r.json()
    layers = {n["layer"] for n in body["chain"]["nodes"]}
    assert layers == set(range(len(body["chain"]["layers"])))  # a node in all four layers
    assert any(n["role"] == "root" for n in body["chain"]["nodes"])
    assert len(body["candidates"]) >= 2 and body["candidates"][0]["is_root"]
    kinds = {e["kind"] for e in body["timeline"]}
    assert {"alert", "change"} <= kinds
    changes = [e for e in body["timeline"] if e["kind"] == "change"]
    assert any(e["likely_trigger"] for e in changes)
    # The change 6 hours before and the upcoming one are outside the window.
    assert {e["title"] for e in changes}.isdisjoint({"DEMO-CHG-102", "DEMO-CHG-103"})
    assert [b["app"] for b in body["blast_radius"]] == ["demo-bitbucket"]


@pytest.mark.parametrize("pid", ["demo-prb-change", "demo-prb-vip", "demo-prb-host", "demo-prb-ldap"])
def test_every_demo_problem_opens_in_the_correlation_view(demo, pid):
    c, _ = demo
    body = c.get(f"/api/correlation/{pid}", headers=HDR).json()
    assert body["chain"]["nodes"] and body["candidates"] and body["timeline"]
    assert any(n["role"] == "root" for n in body["chain"]["nodes"])


def test_demo_problems_are_hidden_outside_stg_demo(demo):
    c, _ = demo
    assert c.get("/api/correlation/demo-prb-nas", headers={"X-Sentinel-Env": "staging"}).status_code == 404


def test_worker_jobs_leave_demo_alerts_and_problems_alone(demo, monkeypatch):
    """The live correlate, alert and escalation jobs must not close, regroup or page on demo rows."""
    from datetime import date

    import sentinel.alerts.notify as notify
    from sentinel.inventory.loader import InventoryStore
    from sentinel.jobs import registry
    from sentinel.jobs.correlate_jobs import _correlate
    from sentinel.oncall.rota import Shift, save_rota
    from sentinel.worker import JobContext

    _, settings = demo
    engine = make_engine(settings.database_url)
    now = datetime.now(timezone.utc)
    store = InventoryStore(ROOT / "fixtures/inventory-example")
    store.reload()
    ctx = JobContext(
        settings=Settings(smtp_host="relay", oncall_region="UTC", escalation_after_min=1, _env_file=None),
        inventory_store=store, writer=None, now=now, metrics=None,
    )
    ctx.engine = engine
    with Session(engine) as s:
        save_rota(s, [Shift(now.date(), "UTC", "p@corp", "sec@corp", "m@corp"), Shift(date.today(), "UTC", "p@corp", "sec@corp", "m@corp")])
        s.commit()
    sent: list = []
    monkeypatch.setattr(notify, "send_email", lambda *a, **k: sent.append(a) or True)

    _correlate(ctx)
    registry._escalate_alerts(ctx)

    with Session(engine) as s:
        assert s.get(ProblemRow, "demo-prb-nas").status == "open"
        assert s.get(ProblemRow, "demo-prb-change").status == "open"
        assert not [p for p in s.scalars(select(ProblemRow)) if not p.id.startswith("demo-")]
        demo_open = s.scalars(select(AlertRow).where(AlertRow.ended_at.is_(None))).all()
        assert demo_open and all(a.escalated_at is None or a.id == "demo-alert-3" for a in demo_open)
    assert sent == []


# --- Plan 14 part C in stg_demo -------------------------------------------------------------

def test_tuning_panel_has_suggestions_from_demo_verdicts(demo):
    c, _ = demo
    body = c.get("/api/correlation/tuning", headers=HDR).json()
    assert body["enough"] and body["verdicts"] >= 20
    w = {x["name"]: x for x in body["weights"]}
    assert w["servicenow_change"]["right"] >= 8 and w["servicenow_change"]["wrong"] == 0
    assert body["yaml"] and body["yaml"].startswith("weights:")
    assert body["missed_roots"][0]["item"] == "shared/demo-nas-emea"
    # Real environments never count demo verdicts.
    assert c.get("/api/correlation/tuning", headers={"X-Sentinel-Env": "staging"}).json()["verdicts"] == 0


def test_verdict_with_actual_root(demo):
    c, _ = demo
    hdr = {**HDR, "X-CSRF-Token": c.cookies.get("sentinel_csrf") or ""}
    r = c.post("/api/problems/demo-prb-change/verdict", json={"verdict": "rejected", "actual_root": "demo-bitbucket/db"}, headers=hdr)
    assert r.status_code == 200 and r.json()["actual_root"] == "demo-bitbucket/db"
    assert c.get("/api/correlation/demo-prb-change", headers=HDR).json()["problem"]["actual_root"] == "demo-bitbucket/db"
    assert c.post("/api/problems/demo-prb-change/verdict", json={"verdict": "maybe"}, headers=hdr).status_code == 422
    r = c.post("/api/problems/demo-prb-change/verdict", json={"verdict": "confirmed", "actual_root": "x"}, headers=hdr)
    assert r.json()["actual_root"] is None


def test_risks_list_upcoming_change_and_single_points(demo):
    c, _ = demo
    body = c.get("/api/risks", headers=HDR).json()
    kinds = {r["kind"] for r in body["items"]}
    assert {"change", "single_point"} <= kinds, body
    chg = next(r for r in body["items"] if r.get("change") == "DEMO-CHG-103")
    assert len(chg["apps"]) >= 2
    staging = c.get("/api/risks", headers={"X-Sentinel-Env": "staging"}).json()
    assert all(r.get("change", "").startswith("DEMO-") is False for r in staging["items"])


def test_missed_incidents_table(demo):
    c, _ = demo
    body = c.get("/api/management/missed", headers=HDR).json()
    assert [i["incident"] for i in body["items"]] == ["DEMO-INC-201", "DEMO-INC-202", "DEMO-INC-203"]
    assert c.get("/api/management/missed", headers={"X-Sentinel-Env": "staging"}).json()["items"] == []


# --- Plan 14 part D (tracing) in stg_demo ---------------------------------------------------

def test_services_and_traces_in_demo(demo):
    c, _ = demo
    body = c.get("/api/services", headers=HDR).json()
    names = {s["name"]: s for s in body["services"]}
    assert names["demo-jenkins-controller"]["app"] == "demo-jenkins"
    assert any(e["client"] == "demo-jenkins-controller" and e["server"] == "demo-artifactory" for e in body["edges"])
    svc = c.get("/api/services/demo-artifactory", headers=HDR).json()
    assert svc["operations"] and svc["callers"]
    assert c.get("/api/services/nope", headers=HDR).status_code == 404
    traces = c.get("/api/traces?service=demo-jenkins-controller", headers=HDR).json()["traces"]
    assert traces and all(t["service"] == "demo-jenkins-controller" for t in traces)
    one = c.get(f"/api/traces/{traces[0]['trace_id']}", headers=HDR).json()
    assert one["spans"][0]["service"] == "demo-jenkins-controller" and one["spans"][0]["offset_ms"] == 0
    errors = c.get("/api/traces?errors=true", headers=HDR).json()["traces"]
    assert errors and all(t["error"] for t in errors)
    assert c.get("/api/traces/not-a-trace", headers={"X-Sentinel-Env": "staging"}).status_code in (422, 503)


def test_demo_drift_shows_discovered_connections_and_calls(demo):
    c, _ = demo
    findings = c.get("/api/inventory/drift", headers=HDR).json()["findings"]
    items = {(f["kind"], f["item"]) for f in findings}
    assert ("undeclared_dependency", "demo-bitbucket -> demo-artifactory") in items
    assert ("unknown_peer", "198.51.100.77") in items
    body = c.get("/api/inventory/map", headers=HDR).json()
    kinds = {ln["kind"] for ln in body["links"]}
    assert {"connects_to", "calls", "mounts"} <= kinds
