from datetime import datetime, timedelta, timezone
import httpx
import pytest

from sentinel.actions.executors import JenkinsExecutor
from sentinel.actions.runner import ActionNotAllowed, ActionRunner, TooManyRuns
from sentinel.approvals.requests import Request
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component, FixAction


def _inv():
    fa = FixAction(id="clear-ws", title="Clear", type="jenkins", target="ops/clear", risk="low")
    c = Component(id="ctl", kind="server", name="Ctl", owner_group="dev", hosts=["jnk-01"], fix_actions=["clear-ws"])
    return Inventory(
        apps={"jenkins": AppFile(app="jenkins", name="Jenkins", owner_group="dev", snow_ci="CI-1", components=[c], fix_actions=[fa])},
        components={"jenkins/ctl": c},
    )


def test_action_not_in_yaml_is_refused():
    runner = ActionRunner(_inv(), {})
    req = Request("r1", "fix_action", {"component_id": "jenkins/ctl", "action_id": "rm-rf"}, None, "low", "op", state="approved")
    with pytest.raises(ActionNotAllowed):
        runner.run(req)


def test_jenkins_not_configured_says_what_to_set():
    """Without SENTINEL_JENKINS_URL there is no Jenkins executor: the refusal names the setting."""
    runner = ActionRunner(_inv(), {})
    req = Request("r1", "fix_action", {"component_id": "jenkins/ctl", "action_id": "clear-ws"}, None, "low", "op", state="approved")
    with pytest.raises(ActionNotAllowed, match="SENTINEL_JENKINS_URL"):
        runner.run(req)


def test_executor_never_called_before_approved():
    called = False

    class FakeExec:
        def execute(self, action, host, req_id):
            nonlocal called
            called = True

    runner = ActionRunner(_inv(), {"jenkins": FakeExec()})
    req = Request("r1", "fix_action", {"component_id": "jenkins/ctl", "action_id": "clear-ws"}, None, "low", "op", state="pending")
    with pytest.raises(ActionNotAllowed):
        runner.run(req)
    assert called is False


def test_jenkins_failure_and_timeout():
    def handler_fail(req: httpx.Request) -> httpx.Response:
        if "buildWithParameters" in req.url.path:
            return httpx.Response(201, headers={"Location": "http://jnk/queue/item/1/"})
        if "/queue/item/" in req.url.path:
            return httpx.Response(200, json={"executable": {"number": 5}})
        if "/api/json" in req.url.path:
            return httpx.Response(200, json={"building": False, "result": "FAILURE"})
        if "/consoleText" in req.url.path:
            return httpx.Response(200, text="line1\nERROR: failed")
        return httpx.Response(404)

    ex = JenkinsExecutor("http://jnk", "u", "p", http=httpx.Client(transport=httpx.MockTransport(handler_fail)), sleep_fn=lambda _s: None)
    runner = ActionRunner(_inv(), {"jenkins": ex})
    req = Request("r1", "fix_action", {"component_id": "jenkins/ctl", "action_id": "clear-ws"}, None, "low", "op", state="approved")
    res = runner.run(req)
    assert res.state == "failed"
    assert "ERROR: failed" in res.output_tail

    t = [0.0]

    def handler_hang(req: httpx.Request) -> httpx.Response:
        t[0] += 1000.0
        if "buildWithParameters" in req.url.path:
            return httpx.Response(201, headers={"Location": "http://jnk/queue/item/1/"})
        if "/queue/item/" in req.url.path:
            return httpx.Response(200, json={"executable": {"number": 5}})
        if "/api/json" in req.url.path:
            return httpx.Response(200, json={"building": True})
        return httpx.Response(200, text="")

    ex_to = JenkinsExecutor("http://jnk", "u", "p", http=httpx.Client(transport=httpx.MockTransport(handler_hang)), sleep_fn=lambda _s: None, clock=lambda: t[0])
    res_to = ActionRunner(_inv(), {"jenkins": ex_to}).run(req)
    assert res_to.state == "timed_out"


def test_fourth_run_within_hour_refused_and_reset():
    class OkExec:
        def execute(self, action, host, req_id):
            return "done", "ok"

    now = [datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)]
    runner = ActionRunner(_inv(), {"jenkins": OkExec()}, clock=lambda: now[0])
    req = Request("r1", "fix_action", {"component_id": "jenkins/ctl", "action_id": "clear-ws"}, None, "low", "op", state="approved")
    for _ in range(3):
        assert runner.run(req).state == "done"

    with pytest.raises(TooManyRuns):
        runner.run(req)

    runner.reset_breaker("jenkins/ctl", "clear-ws")
    assert runner.run(req).state == "done"


def test_resolve_script_refuses_traversal_and_missing_file_before_connect(tmp_path):
    from sentinel.actions.executors import SshExecutor, WinRmExecutor, resolve_script

    (tmp_path / "actions").mkdir()
    (tmp_path / "actions" / "ok.ps1").write_text("Write-Output ok", encoding="utf-8")
    assert resolve_script(tmp_path, "ok.ps1") == (tmp_path / "actions" / "ok.ps1").resolve()

    for bad in ("../../windows/system32/x.ps1", "missing.ps1"):
        with pytest.raises(ActionNotAllowed):
            resolve_script(tmp_path, bad)

        fa = FixAction(id="bad", title="Bad", type="winrm", target=bad, risk="low")
        with pytest.raises(ActionNotAllowed):
            WinRmExecutor(user="u", password="p", inventory_dir=tmp_path).execute(fa, "h1", "r1")
        with pytest.raises(ActionNotAllowed):
            SshExecutor(user="u", password="p", inventory_dir=tmp_path).execute(fa, "h1", "r1")


def test_ssh_uses_reject_policy(tmp_path, monkeypatch):
    import paramiko
    from sentinel.actions.executors import SshExecutor

    (tmp_path / "actions").mkdir()
    (tmp_path / "actions" / "fix.sh").write_text("echo ok", encoding="utf-8")
    policies = []

    class FakeSSH:
        def load_system_host_keys(self):
            pass

        def load_host_keys(self, path):
            pass

        def set_missing_host_key_policy(self, policy):
            policies.append(type(policy))

        def connect(self, **kw):
            raise paramiko.SSHException("Host key rejected")

        def close(self):
            pass

    monkeypatch.setattr(paramiko, "SSHClient", FakeSSH)
    fa = FixAction(id="fx", title="F", type="ssh", target="fix.sh", risk="low")
    with pytest.raises(paramiko.SSHException):
        SshExecutor(user="u", password="p", inventory_dir=tmp_path).execute(fa, "unknown-host", "r1")
    assert policies == [paramiko.RejectPolicy]


def test_action_runner_reads_inventory_store_after_reload(tmp_path):
    from sentinel.inventory.loader import InventoryStore

    (tmp_path / "apps").mkdir()
    (tmp_path / "apps" / "jenkins.yaml").write_text(
        (tmp_path / "apps" / "jenkins.yaml").write_text(
            "app: jenkins\nname: Jenkins\nowner_group: ops\nsnow_ci: CI-1\ncomponents:\n"
            "  - id: ctl\n    kind: server\n    name: Ctl\n    owner_group: ops\n    hosts: [h1]\n",
            encoding="utf-8",
        )
        and ""
    )
    (tmp_path / "apps" / "jenkins.yaml").write_text(
        "app: jenkins\nname: Jenkins\nowner_group: ops\nsnow_ci: CI-1\ncomponents:\n"
        "  - id: ctl\n    kind: server\n    name: Ctl\n    owner_group: ops\n    hosts: [h1]\n",
        encoding="utf-8",
    )
    store = InventoryStore(tmp_path)
    assert store.reload().errors == []
    runner = ActionRunner(store, {"jenkins": type("E", (), {"execute": lambda *a: ("done", "ok")})()})

    req = Request("r1", "fix_action", {"component_id": "jenkins/ctl", "action_id": "new-fix"}, None, "low", "op", state="approved")
    with pytest.raises(ActionNotAllowed):
        runner.run(req)

    (tmp_path / "apps" / "jenkins.yaml").write_text(
        "app: jenkins\nname: Jenkins\nowner_group: ops\nsnow_ci: CI-1\ncomponents:\n"
        "  - id: ctl\n    kind: server\n    name: Ctl\n    owner_group: ops\n    hosts: [h1]\n"
        "    fix_actions: [new-fix]\n"
        "fix_actions:\n"
        "  - id: new-fix\n    title: New\n    type: jenkins\n    target: job1\n    risk: low\n",
        encoding="utf-8",
    )
    assert store.reload().errors == []
    assert runner.run(req).state == "done"


def test_breaker_reset_is_stored_in_the_database(tmp_path):
    import uuid

    from sqlalchemy.orm import Session

    from sentinel.actions.runner import ActionRunRow
    import sentinel.models  # noqa: F401  (all tables, including audit_events)
    from sentinel.db import Base, make_engine

    engine = make_engine(f"sqlite:///{tmp_path / 'runs.db'}")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as s:
        for i in range(3):
            s.add(ActionRunRow(id=str(uuid.uuid4()), request_id=f"r{i}", component_id="jenkins/ctl", action_id="clear-ws",
                               state="done", output_tail="", started_at=now - timedelta(minutes=10 + i),
                               ended_at=now - timedelta(minutes=9 + i), run_by="op"))
        s.commit()
    req = Request("r9", "fix_action", {"component_id": "jenkins/ctl", "action_id": "clear-ws"}, None, "low", "op", state="approved")
    runner = ActionRunner(_inv(), {"jenkins": object()}, engine=engine)
    with pytest.raises(TooManyRuns):
        runner.validate_and_check_breaker(req)

    # A new runner (e.g. after an API restart) still sees the reset.
    runner.reset_breaker("jenkins/ctl", "clear-ws", actor="admin1")
    fresh = ActionRunner(_inv(), {"jenkins": object()}, engine=engine)
    action, _executor, host = fresh.validate_and_check_breaker(req)
    assert action.id == "clear-ws" and host == "jnk-01"
