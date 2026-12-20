"""Fix actions that reference action-templates.yaml: validation, expansion and the runner."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from sentinel.actions.runner import ActionNotAllowed, ActionRunner
from sentinel.approvals.requests import Approval, Request
from sentinel.inventory.action_templates import expand_template, resolve_fix_action
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component, FixAction

TPL = {
    "restart_svc": {"type": "ssh", "risk": "low", "target": "restart.sh {service}", "params": {"service": "^[a-z0-9-]+$"}},
    "two": {"type": "winrm", "target": "Do {a} {b}", "params": {"a": "^x$", "b": "^y$"}},
    "weird": {"type": "rm-rf", "target": "x"},
}


def test_model_requires_type_target_or_template() -> None:
    FixAction(id="aa", title="A", type="ssh", target="x.sh")
    FixAction(id="bb", title="B", template="restart_svc", params={"service": "web"})
    with pytest.raises(ValidationError):
        FixAction(id="cc", title="C")
    with pytest.raises(ValidationError):
        FixAction(id="dd", title="D", template="restart_svc", type="ssh", target="x")


@pytest.mark.parametrize(
    ("params", "msg"),
    [
        ({}, "Missing params"),
        ({"service": "web", "other": "1"}, "Unknown params"),
        ({"service": "web;rm"}, "Unsafe"),
        ({"service": "WEB"}, "does not match"),
    ],
)
def test_expand_rejects_bad_params(params: dict, msg: str) -> None:
    with pytest.raises(ValueError, match=msg):
        expand_template("restart_svc", params, TPL)


def test_expand_rejects_unknown_template_and_type() -> None:
    with pytest.raises(ValueError, match="Unknown action template"):
        expand_template("nope", {}, TPL)
    with pytest.raises(ValueError, match="unknown type"):
        expand_template("weird", {}, TPL)


def test_resolve_fills_type_target_risk() -> None:
    fa = FixAction(id="rr", title="R", template="two", params={"a": "x", "b": "y"})
    out = resolve_fix_action(fa, TPL)
    assert (out.type, out.target, out.risk, out.template) == ("winrm", "Do x y", "normal", None)
    plain = FixAction(id="pp", title="P", type="ssh", target="z.sh")
    assert resolve_fix_action(plain, TPL) is plain


class _Exec:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def execute(self, action, host, req_id):
        self.calls.append((action.target, host))
        return "done", "ok"


def _inv(fa: FixAction) -> Inventory:
    app = AppFile(
        app="web",
        name="Web",
        owner_group="g",
        snow_ci="CI",
        components=[Component(id="srv", kind="server", name="S", owner_group="g", hosts=["web01"], fix_actions=[fa.id])],
        fix_actions=[fa],
    )
    return Inventory(apps={"web": app}, components={"web/srv": app.components[0]}, shared={})


def _req(action_id: str) -> Request:
    now = datetime.now(timezone.utc)
    return Request(
        id="r1", kind="fix_action", subject={"component_id": "web/srv", "action_id": action_id}, priority=None,
        risk="low", requested_by="op", state="approved",
        approvals=[Approval(by="op2", role="operator", at=now), Approval(by="mgr", role="manager", at=now)], emergency=False,
    )


def test_runner_expands_template_and_runs_on_component_host(tmp_path) -> None:
    path = tmp_path / "action-templates.yaml"
    path.write_text("restart_svc:\n  type: ssh\n  target: 'restart.sh {service}'\n  params:\n    service: '^[a-z]+$'\n", encoding="utf-8")
    ex = _Exec()
    fa = FixAction(id="restart-web", title="R", template="restart_svc", params={"service": "nginx"})
    runner = ActionRunner(_inv(fa), {"ssh": ex}, templates_path=path)
    run = runner.run(_req("restart-web"))
    assert run.state == "done"
    assert ex.calls == [("restart.sh nginx", "web01")]


def test_runner_refuses_broken_template(tmp_path) -> None:
    path = tmp_path / "action-templates.yaml"
    path.write_text("restart_svc:\n  type: ssh\n  target: 'restart.sh {service}'\n  params:\n    service: '^[a-z]+$'\n", encoding="utf-8")
    fa = FixAction(id="restart-web", title="R", template="restart_svc", params={"service": "NGINX"})
    runner = ActionRunner(_inv(fa), {"ssh": _Exec()}, templates_path=path)
    with pytest.raises(ActionNotAllowed):
        runner.run(_req("restart-web"))


def test_setup_check_lists_broken_template_reference(tmp_path) -> None:
    from sentinel.setup_check import _template_gaps

    path = tmp_path / "action-templates.yaml"
    path.write_text("restart_svc:\n  type: ssh\n  target: 'restart.sh {service}'\n  params:\n    service: '^[a-z]+$'\n", encoding="utf-8")
    good = FixAction(id="good-one", title="G", template="restart_svc", params={"service": "web"})
    bad = FixAction(id="bad-one", title="B", template="missing_tpl")
    app = AppFile(app="web", name="Web", owner_group="g", snow_ci="CI", components=[], fix_actions=[good, bad])
    gaps = _template_gaps(Inventory(apps={"web": app}), path)
    assert [(g.where, g.what) for g in gaps] == [("web.yaml", "fix action bad-one: Unknown action template 'missing_tpl'")]


def test_setup_check_names_credentials_and_licences_that_cannot_give_a_date():
    from sentinel.config import Settings
    from sentinel.inventory.loader import Inventory
    from sentinel.inventory.models import AppFile, Component, Credential
    from sentinel.setup_check import _credential_gaps

    app = AppFile(
        app="jenkins", name="Jenkins", owner_group="ops", snow_ci="CI-1",
        components=[Component(id="url", kind="url", name="UI", owner_group="ops", url="https://jenkins.corp.local")],
        credentials=[
            Credential(id="web-cert", kind="certificate", expires_from="cyberark_file", safe="FILL-safe", object="FILL-object"),
            Credential(id="web-key", kind="private_key", expires_from="cyberark", object="jnk-key", paired_with="web-cert"),
            Credential(id="svc", kind="password", expires_from="cyberark", object="svc-jenkins"),
            Credential(id="tok", kind="api_token", expires_from="manual"),
            Credential(id="tls", kind="certificate", expires_from="tls", tls_endpoints=["FILL-host:443"]),
            Credential(id="good", kind="certificate", expires_from="tls", tls_endpoints=["jenkins.corp.local:443"]),
        ],
    )
    inv = Inventory(apps={"jenkins": app})
    s = Settings(cyberark_pvwa_url="", cyberark_expiry_property="FILL-cyberark-expiry-property")
    whats = [g.what for g in _credential_gaps(inv, s)]
    assert "credential web-cert: fill object (CyberArk account name)" in whats
    assert "credential web-cert: fill safe" in whats
    assert any(w.startswith("credential svc: PVWA expiry property unknown") for w in whats)
    assert "credential tok: expires_from manual needs expires_at" in whats
    assert any(w.startswith("credential tls: expires_from tls needs") for w in whats)
    assert not any("web-key" in w or "good" in w for w in whats)
    assert any("SENTINEL_CYBERARK_PVWA_URL" in w for w in whats)

    s2 = Settings(cyberark_pvwa_url="https://pvwa.corp.local", cyberark_expiry_property="ExpiryDate")
    whats2 = [g.what for g in _credential_gaps(inv, s2)]
    assert not any("svc" in w for w in whats2)
    assert not any("PVWA_URL" in w for w in whats2)
