import base64
import hashlib
import hmac
import json
from pathlib import Path
import time

from fastapi.testclient import TestClient

from sentinel.approvals.requests import RequestRow
from sentinel.auth.ldap import Directory, DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.notify.chat_send import build_alert_card, build_approval_card, post_chat_card
from sentinel.secrets import configure_secrets


class _ChatDir(Directory):
    def authenticate(self, username: str, password: str) -> DirectoryUser | None:
        return None

    def groups(self, username: str) -> list[str]:
        return {
            "viewer1": ["sentinel-viewers"],
            "op1": ["sentinel-operators"],
            "mgr1": ["sentinel-managers"],
            "req1": ["sentinel-operators"],
        }.get(username, [])


def _slack_headers(secret: str, body: bytes, ts: int | None = None) -> dict[str, str]:
    t = str(ts if ts is not None else int(time.time()))
    sig = "v0=" + hmac.new(secret.encode("utf-8"), f"v0:{t}:".encode("utf-8") + body, hashlib.sha256).hexdigest()
    return {"X-Slack-Signature": sig, "X-Slack-Request-Timestamp": t}


def test_chatops_cards_and_disabled_noop() -> None:
    s_off = Settings(chatops_enabled=False)
    assert post_chat_card(s_off, build_alert_card("slack", "a-1", "High CPU", "jenkins", "critical")) is False
    teams_card = build_approval_card("teams", "req-1", "fix_action", "Restart pod", "jenkins")
    assert teams_card["attachments"][0]["content"]["type"] == "AdaptiveCard"


def test_chatops_callback_signatures_roles_and_approval_policy(tmp_path: Path, monkeypatch) -> None:
    secret = "test-chatops-secret-123"
    monkeypatch.setenv("SENTINEL_SECRET_CHATOPS_SIGNING_SECRET", secret)
    root = Path(__file__).resolve().parents[2]
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'chatops.db'}",
            inventory_dir=str(root / "fixtures/inventory-example"),
            secrets_file=str(root / "config" / "secrets.yaml"),
            secret_provider="env",
            environment="staging",
            environments=["staging"],
            session_secret="test-secret-key-at-least-32-bytes-long",
            chatops_enabled=True,
        ),
        directory=_ChatDir(),
    )
    app.state.directory = _ChatDir()
    with app.state.session_factory() as s:
        s.add(
            RequestRow(
                id="req-100",
                kind="incident",
                subject={"component_id": "jenkins/ctl"},
                priority=1,
                risk="normal",
                requested_by="req1",
                state="pending",
                approvals=[],
            )
        )
        s.commit()

    c = TestClient(app)

    # 1. Invalid / stale signature -> 401
    bad_body = json.dumps({"user": "op1", "action": "approve", "target_id": "req-100"}).encode()
    assert c.post("/api/chatops/callback", content=bad_body, headers={"X-Slack-Signature": "v0=bad", "X-Slack-Request-Timestamp": str(int(time.time()))}).status_code == 401
    assert c.post("/api/chatops/callback", content=bad_body, headers=_slack_headers(secret, bad_body, ts=int(time.time()) - 600)).status_code == 401

    # 2. User not in AD group -> refused
    nogrp = json.dumps({"user": "stranger", "action": "approve", "target_id": "req-100"}).encode()
    r_nogrp = c.post("/api/chatops/callback", content=nogrp, headers=_slack_headers(secret, nogrp))
    assert r_nogrp.status_code == 200
    assert r_nogrp.json()["ok"] is False

    # 3. Viewer refused
    v_body = json.dumps({"user": "viewer1", "action": "approve", "target_id": "req-100"}).encode()
    r_v = c.post("/api/chatops/callback", content=v_body, headers=_slack_headers(secret, v_body))
    assert r_v.json()["ok"] is False

    # 4. Self-approval refused
    self_body = json.dumps({"user": "req1", "action": "approve", "target_id": "req-100"}).encode()
    r_self = c.post("/api/chatops/callback", content=self_body, headers=_slack_headers(secret, self_body))
    assert r_self.json()["ok"] is False

    # 5. Operator approves -> pending, same operator twice refused
    op_body = json.dumps({"user": "op1", "action": "approve", "target_id": "req-100"}).encode()
    r_op = c.post("/api/chatops/callback", content=op_body, headers=_slack_headers(secret, op_body))
    assert r_op.json() == {"ok": True, "request_id": "req-100", "state": "pending", "by": "op1"}
    with app.state.session_factory() as s:
        from sentinel.audit import AuditEvent

        assert s.query(AuditEvent).filter(AuditEvent.action == "chatops.request.approve").count() == 1
    r_op2 = c.post("/api/chatops/callback", content=op_body, headers=_slack_headers(secret, op_body))
    assert r_op2.json()["ok"] is False

    # 6. Manager approves via Teams HMAC -> approved
    mgr_body = json.dumps({"user": "mgr1@corp.local", "action": "approve", "target_id": "req-100"}).encode()
    b64_secret = base64.b64encode(b"teams-secret-key").decode("ascii")
    monkeypatch.setenv("SENTINEL_SECRET_CHATOPS_SIGNING_SECRET", b64_secret)
    configure_secrets(app.state.settings)
    teams_sig = "HMAC " + base64.b64encode(hmac.new(b"teams-secret-key", mgr_body, hashlib.sha256).digest()).decode("ascii")
    r_mgr = c.post("/api/chatops/callback", content=mgr_body, headers={"Authorization": teams_sig})
    assert r_mgr.json() == {"ok": True, "request_id": "req-100", "state": "approved", "by": "mgr1"}


def _app(tmp_path: Path, enabled: bool):
    root = Path(__file__).resolve().parents[2]
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'chatops2.db'}",
            inventory_dir=str(root / "fixtures/inventory-example"),
            secrets_file=str(root / "config" / "secrets.yaml"),
            secret_provider="env",
            environment="staging",
            environments=["staging"],
            session_secret="test-secret-key-at-least-32-bytes-long",
            chatops_enabled=enabled,
        ),
        directory=_ChatDir(),
    )
    app.state.directory = _ChatDir()
    return app


def test_chatops_off_slack_form_and_reject(tmp_path: Path, monkeypatch) -> None:
    from urllib.parse import urlencode

    secret = "test-chatops-secret-456"
    monkeypatch.setenv("SENTINEL_SECRET_CHATOPS_SIGNING_SECRET", secret)
    body = json.dumps({"user": "op1", "action": "approve", "target_id": "req-200"}).encode()

    # Switched off: the route answers 404 even with a valid signature.
    (tmp_path / "off").mkdir()
    off = TestClient(_app(tmp_path / "off", False))
    assert off.post("/api/chatops/callback", content=body, headers=_slack_headers(secret, body)).status_code == 404

    app = _app(tmp_path, True)
    with app.state.session_factory() as s:
        s.add(RequestRow(id="req-200", kind="fix_action", subject={"component_id": "jenkins/ctl", "action_id": "restart"},
                         priority=None, risk="normal", requested_by="req1", state="pending", approvals=[]))
        s.commit()
    c = TestClient(app)

    # Real Slack interactivity shape: form-encoded payload=<json>.
    slack = {"type": "block_actions", "user": {"id": "U1", "username": "op1"},
             "actions": [{"action_id": "reject", "value": "req-200"}], "response_url": ""}
    form = urlencode({"payload": json.dumps(slack)}).encode()
    headers = {**_slack_headers(secret, form), "Content-Type": "application/x-www-form-urlencoded"}
    r = c.post("/api/chatops/callback", content=form, headers=headers)
    assert r.status_code == 200
    assert r.json()["ok"] is True and r.json()["state"] == "rejected"

    # Unknown action is refused.
    bad = json.dumps({"user": "op1", "action": "delete", "target_id": "req-200"}).encode()
    assert c.post("/api/chatops/callback", content=bad, headers=_slack_headers(secret, bad)).status_code == 400
