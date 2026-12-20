"""Final plan E2.1: recovery check after a fix action (verify: expr, within_minutes)."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import time

from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from sentinel.actions.verify import check_pending, is_recovered
from sentinel.approvals.requests import RequestRow
from sentinel.audit import AuditEvent
from sentinel.config import Settings
from sentinel.inventory.models import FixAction
from sentinel.main import create_app
from sentinel.stores.metrics import Sample
from tests.actions.test_actions_api import FakeDir, _login
from tests.conftest import copy_example_hosts

ROOT = Path(__file__).parents[3]


def _inv(tmp_path, verify_block: str) -> Path:
    inv_dir = tmp_path / "inv"
    (inv_dir / "apps").mkdir(parents=True)
    (inv_dir / "shared.yaml").write_text((ROOT / "fixtures/inventory-example/shared.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    text = (ROOT / "fixtures/inventory-example/apps/jenkins.yaml").read_text(encoding="utf-8")
    old = "    target: ops/clear-workspace\n    risk: low\n"
    assert old in text
    (inv_dir / "apps" / "jenkins.yaml").write_text(text.replace(old, old + verify_block), encoding="utf-8")
    copy_example_hosts(inv_dir / "apps")
    return inv_dir


class FakeMetrics:
    def __init__(self, answers):
        self.answers = list(answers)
        self.queries = []

    def instant(self, q, extra_filters=None, time=None):
        self.queries.append(q)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return a


def _sample(v):
    return Sample({"sentinel_component": "jenkins/controller-1"}, v, datetime.now(timezone.utc))


def test_verify_block_is_validated():
    fa = FixAction(id="restart-svc", title="Restart", type="jenkins", target="ops/restart", verify={"expr": "up == 1"})
    assert fa.verify.within_minutes == 10
    with pytest.raises(ValidationError):
        FixAction(id="restart-svc", title="Restart", type="jenkins", target="ops/restart", verify={"expr": ""})
    with pytest.raises(ValidationError):
        FixAction(id="restart-svc", title="Restart", type="jenkins", target="ops/restart", verify={"expr": "up", "within": 5})


def test_is_recovered_rules():
    assert not is_recovered([])
    assert is_recovered([_sample(1.0)])
    assert not is_recovered([_sample(1.0), _sample(0.0)])
    assert not is_recovered([_sample(float("nan"))])


def _run_fix(tmp_path, verify_block):
    app = create_app(
        Settings(environment="staging", inventory_dir=_inv(tmp_path, verify_block), database_url=f"sqlite:///{tmp_path / 'v.db'}",
                 directory="fake", secret_provider="env", manager_emails=["mgr@corp.example"]),
        directory=FakeDir(),
    )

    class FakeExec:
        def execute(self, action, host, req_id):
            return "done", "restarted"

    app.state.action_executors = {"jenkins": FakeExec()}
    c = TestClient(app)
    _login(c, "operator")
    rid = c.post("/api/actions/request", json={"component_id": "jenkins/controller-1", "action_id": "clear-workspace"}).json()["id"]
    _login(c, "manager")
    assert c.post(f"/api/approvals/{rid}/approve").status_code == 200
    run_id = c.post(f"/api/actions/{rid}/run").json()["run_id"]
    for _ in range(60):
        if c.get(f"/api/actions/runs/{run_id}").json()["state"] != "running":
            break
        time.sleep(0.05)
    return app, c, rid


def _subject(app, rid):
    with Session(app.state.engine) as s:
        return dict(s.get(RequestRow, rid).subject)


def test_done_run_gets_pending_verify_then_verified(tmp_path):
    app, c, rid = _run_fix(tmp_path, '    verify: {expr: "max(jenkins_controller_up) == 1", within_minutes: 5}\n')
    v = _subject(app, rid)["verify"]
    assert v["state"] == "pending" and v["within_minutes"] == 5
    now = datetime.fromisoformat(v["started_at"]) + timedelta(minutes=1)
    sent = []
    m = FakeMetrics([[], [_sample(1.0)]])
    assert check_pending(app.state.engine, m, app.state.settings, now, notify=lambda *a: sent.append(a)) == []
    done = check_pending(app.state.engine, m, app.state.settings, now + timedelta(minutes=1), notify=lambda *a: sent.append(a))
    assert done == [(rid, "verified")]
    assert m.queries == ["max(jenkins_controller_up) == 1"] * 2
    assert _subject(app, rid)["verify"]["state"] == "verified"
    assert sent == []
    # The Approvals list carries the result for the UI.
    item = next(r for r in c.get("/api/approvals").json()["requests"] if r["id"] == rid)
    assert item["subject"]["verify"]["state"] == "verified"
    with Session(app.state.engine) as s:
        assert any(e.action == "fix_action.verify" for e in s.query(AuditEvent).all())


def test_not_recovered_after_deadline_notifies_managers(tmp_path):
    app, _c, rid = _run_fix(tmp_path, '    verify: {expr: "max(jenkins_controller_up) == 1", within_minutes: 2}\n')
    start = datetime.fromisoformat(_subject(app, rid)["verify"]["started_at"])
    sent = []
    m = FakeMetrics([[_sample(0.0)]])
    assert check_pending(app.state.engine, m, app.state.settings, start + timedelta(minutes=1), notify=lambda *a: sent.append(a)) == []
    done = check_pending(app.state.engine, m, app.state.settings, start + timedelta(minutes=3), notify=lambda *a: sent.append(a))
    assert done == [(rid, "not_recovered")]
    assert len(sent) == 1 and sent[0][3] == ["mgr@corp.example"] and "did not recover" in sent[0][1]
    # Checked once: a second pass does nothing.
    assert check_pending(app.state.engine, m, app.state.settings, start + timedelta(minutes=4), notify=lambda *a: sent.append(a)) == []


def test_metrics_never_reachable_gives_unknown_not_verified(tmp_path):
    app, _c, rid = _run_fix(tmp_path, '    verify: {expr: "up", within_minutes: 1}\n')
    start = datetime.fromisoformat(_subject(app, rid)["verify"]["started_at"])
    sent = []
    m = FakeMetrics([RuntimeError("connection refused")])
    done = check_pending(app.state.engine, m, app.state.settings, start + timedelta(minutes=2), notify=lambda *a: sent.append(a))
    assert done == [(rid, "unknown")]
    assert "connection refused" in _subject(app, rid)["verify"]["detail"]
    assert len(sent) == 1 and "could not be checked" in sent[0][1]


def test_action_without_verify_has_no_check(tmp_path):
    app, _c, rid = _run_fix(tmp_path, "")
    assert "verify" not in _subject(app, rid)
