"""Signed bidirectional ChatOps action handler (Slack / Teams interactive callbacks)."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import time
from typing import Any, Literal

from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertRow
from sentinel.audit import record as audit_record
from sentinel.auth.roles import Role, SessionUser, role_for_groups


def verify_chatops_signature(
    secret: str,
    timestamp: str,
    body: bytes,
    signature: str,
    max_age_s: int = 300,
    now_ts: float | None = None,
) -> bool:
    """Verify Slack v0 HMAC signature with a 5-minute replay window."""
    if not secret or not signature or not timestamp:
        return False
    try:
        ts_int = int(timestamp)
    except ValueError:
        return False
    cur = now_ts if now_ts is not None else time.time()
    if abs(cur - ts_int) > max_age_s:
        return False
    base = f"v0:{timestamp}:".encode("utf-8") + body
    expected = "v0=" + hmac.new(secret.encode("utf-8"), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def verify_teams_signature(secret_b64: str, body: bytes, auth_header: str) -> bool:
    """Verify Microsoft Teams outgoing-webhook HMAC-SHA256 Authorization header."""
    if not secret_b64 or not auth_header or not auth_header.startswith("HMAC "):
        return False
    try:
        key = base64.b64decode(secret_b64)
    except Exception:  # noqa: BLE001
        return False
    expected = base64.b64encode(hmac.new(key, body, hashlib.sha256).digest()).decode("ascii")
    return hmac.compare_digest(expected, auth_header[5:].strip())


def resolve_chat_user(directory: Any, settings: Any, username_or_email: str) -> SessionUser | None:
    """Map a Slack/Teams user identity to a SENTINEL SessionUser via AD groups."""
    raw = (username_or_email or "").strip()
    if not raw:
        return None
    short = raw.split("@", 1)[0].split("\\", 1)[-1]
    groups = directory.groups(short)
    role = role_for_groups(groups, getattr(settings, "group_roles", {}))
    if role is None:
        return None
    return SessionUser(
        username=short,
        display_name=short,
        role=role,
        environments=[getattr(settings, "environment", "prod")],
    )


def handle_chatops_action(
    session: Session,
    actor: str,
    action: Literal["acknowledge"],
    target_id: str,
) -> dict[str, Any]:
    """Acknowledge an alert from chat. Approve and reject are not handled here: the callback
    route sends them through api.approvals.apply_approve / apply_reject, the same policy code
    the web uses (business hours, two people, manager notice, ServiceNow incidents)."""
    if action != "acknowledge":
        return {"ok": False, "detail": f"Unsupported action: {action}"}
    row = session.get(AlertRow, target_id)
    if row is None:
        return {"ok": False, "detail": "Alert not found"}
    row.acknowledged_by = actor
    row.acknowledged_at = datetime.now(timezone.utc)
    audit_record(session, actor=actor, action="chatops.alert.acknowledge", target=target_id, detail={"rule_id": row.rule_id})
    session.commit()
    return {"ok": True, "alert_id": target_id, "acknowledged_by": actor}


def parse_callback(raw: bytes, content_type: str) -> dict[str, str]:
    """Normalise the three body shapes SENTINEL accepts into user, action, target_id, reason, response_url.

    - Slack interactivity: form-encoded ``payload=<json>`` with ``user`` and ``actions[0]``
      (``action_id`` = approve/reject/acknowledge, ``value`` = request or alert id) and ``response_url``.
    - Teams (bot or Power Automate flow forwarding an Adaptive Card Action.Submit): an Activity
      with ``from`` (``userPrincipalName``/``aadObjectId``/``name``) and ``value`` holding the card's
      ``data`` (``action``, ``target_id``).
    - Plain JSON ``{"user", "action", "target_id", "reason", "response_url"}`` (tests, relays).
    """
    import json
    from urllib.parse import parse_qs

    body = raw.decode("utf-8") if raw else ""
    if "application/x-www-form-urlencoded" in (content_type or "") or body.startswith("payload="):
        form = parse_qs(body)
        data = json.loads((form.get("payload") or ["{}"])[0] or "{}")
        user = data.get("user") or {}
        act = (data.get("actions") or [{}])[0]
        return {
            "user": str(user.get("email") or user.get("username") or user.get("name") or ""),
            "action": str(act.get("action_id") or ""),
            "target_id": str(act.get("value") or ""),
            "reason": "Rejected in Slack",
            "response_url": str(data.get("response_url") or ""),
        }
    data = json.loads(body or "{}")
    if isinstance(data, dict) and isinstance(data.get("from"), dict):
        frm = data["from"]
        val = data.get("value") or {}
        return {
            "user": str(frm.get("userPrincipalName") or frm.get("email") or frm.get("name") or ""),
            "action": str(val.get("action") or ""),
            "target_id": str(val.get("target_id") or ""),
            "reason": str(val.get("reason") or "Rejected in Teams"),
            "response_url": "",
        }
    return {
        "user": str(data.get("user") or data.get("username") or ""),
        "action": str(data.get("action") or ""),
        "target_id": str(data.get("target_id") or ""),
        "reason": str(data.get("reason") or "Rejected via ChatOps"),
        "response_url": str(data.get("response_url") or ""),
    }
