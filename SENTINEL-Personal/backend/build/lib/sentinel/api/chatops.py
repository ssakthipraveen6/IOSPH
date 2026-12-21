"""Signed ChatOps callback endpoint (POST /api/chatops/callback).

Off unless SENTINEL_CHATOPS_ENABLED=true. Every call must carry a valid Slack v0 signature
(5-minute window) or a Teams HMAC header. The chat user is looked up in AD and gets the same
role as a web sign-in. Approve and reject run the same policy code as the Approvals page.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from sentinel.api.approvals import apply_approve, apply_reject
from sentinel.approvals.requests import NotAllowed, RequestRow
from sentinel.audit import record as audit_record
from sentinel.db import get_session
from sentinel.notify.chat_send import update_chat_card
from sentinel.notify.chatops import (
    handle_chatops_action,
    parse_callback,
    resolve_chat_user,
    verify_chatops_signature,
    verify_teams_signature,
)
from sentinel.secrets import get_secret

router = APIRouter(prefix="/api/chatops", tags=["chatops"])


@router.post("/callback")
async def chatops_callback(
    request: Request,
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Verify the Slack/Teams signature, map the AD role, run the action, update the card."""
    settings = request.app.state.settings
    if not getattr(settings, "chatops_enabled", False):
        raise HTTPException(status_code=404, detail="ChatOps is switched off")
    raw = await request.body()

    try:
        secret = get_secret(settings.chatops_signing_secret)
    except Exception:  # noqa: BLE001
        secret = ""

    slack_sig = request.headers.get("X-Slack-Signature", "")
    slack_ts = request.headers.get("X-Slack-Request-Timestamp", "")
    teams_auth = request.headers.get("Authorization", "")
    if slack_sig:
        valid = verify_chatops_signature(secret, slack_ts, raw, slack_sig)
    elif teams_auth.startswith("HMAC "):
        valid = verify_teams_signature(secret, raw, teams_auth)
    else:
        valid = False
    if not valid:
        audit_record(session, actor="chatops", action="chatops.callback.rejected", target="signature", detail={"reason": "invalid_signature"})
        session.commit()
        raise HTTPException(status_code=401, detail="Invalid ChatOps signature")

    try:
        msg = parse_callback(raw, request.headers.get("Content-Type", ""))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="Invalid ChatOps payload") from exc
    action, target_id = msg["action"], msg["target_id"]
    if action not in ("acknowledge", "approve", "reject") or not target_id:
        raise HTTPException(status_code=400, detail="Unsupported ChatOps action")

    directory = getattr(request.app.state, "directory", None)
    if directory is None:
        raise HTTPException(status_code=503, detail="Directory unavailable")
    user = resolve_chat_user(directory, settings, msg["user"])
    if user is None:
        audit_record(session, actor=msg["user"] or "unknown", action="chatops.callback.refused", target=target_id, detail={"reason": "not_in_ad_group"})
        session.commit()
        return {"ok": False, "text": "Not allowed: user is not in a SENTINEL AD group."}

    if action == "acknowledge":
        res = handle_chatops_action(session, user.username, "acknowledge", target_id)
        state_msg = f"Acknowledged by {user.username}"
    else:
        row = session.get(RequestRow, target_id)
        if row is None:
            return {"ok": False, "detail": "Request not found"}
        try:
            if action == "approve":
                out = apply_approve(request, session, row, user, via="chatops")
            else:
                out = apply_reject(session, row, user, msg["reason"], via="chatops")
        except NotAllowed as exc:
            return {"ok": False, "detail": str(exc)}
        res = {"ok": True, "request_id": target_id, "state": out["state"], "by": user.username}
        for k in ("incident_state", "incident_number"):
            if k in out:
                res[k] = out[k]
        verb = "Approved" if action == "approve" else "Rejected"
        state_msg = f"{verb} by {user.username}" + (", waiting for the next approver" if out["state"] == "pending" else f" (now {out['state']})")
    if res.get("ok") and msg["response_url"]:
        update_chat_card(msg["response_url"], state_msg)
    return res
