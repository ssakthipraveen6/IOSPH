"""Outgoing ChatOps cards for Slack (Block Kit) and Microsoft Teams (Adaptive Cards)."""
from __future__ import annotations

import logging
from typing import Any

import httpx

from sentinel.net import make_client
from sentinel.secrets import get_secret

logger = logging.getLogger(__name__)


def build_alert_card(
    provider: str,
    alert_id: str,
    title: str,
    app: str,
    severity: str,
    public_url: str = "",
) -> dict[str, Any]:
    """Build a Slack Block Kit or Teams Adaptive Card payload for a P1/P2 alert."""
    link = f"{public_url.rstrip('/')}/alerts?id={alert_id}" if public_url else "/alerts"
    if provider == "teams":
        return {
            "type": "message",
            "attachments": [
                {
                    "contentType": "application/vnd.microsoft.card.adaptive",
                    "content": {
                        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                        "type": "AdaptiveCard",
                        "version": "1.4",
                        "body": [
                            {"type": "TextBlock", "text": f"[{severity.upper()}] {title}", "weight": "Bolder", "size": "Medium"},
                            {"type": "TextBlock", "text": f"Application: {app} · Alert ID: {alert_id}", "isSubtle": True},
                        ],
                        "actions": [
                            {"type": "Action.Submit", "title": "Acknowledge", "data": {"action": "acknowledge", "target_id": alert_id}},
                            {"type": "Action.OpenUrl", "title": "Open Alerts", "url": link},
                        ],
                    },
                }
            ],
        }
    return {
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*[{severity.upper()}] {title}*\nApp: `{app}` · Alert: `{alert_id}`"}},
            {
                "type": "actions",
                "elements": [
                    {"type": "button", "text": {"type": "plain_text", "text": "Acknowledge"}, "style": "primary", "action_id": "acknowledge", "value": alert_id},
                    {"type": "button", "text": {"type": "plain_text", "text": "Open Alerts"}, "url": link},
                ],
            },
        ]
    }


def build_approval_card(
    provider: str,
    req_id: str,
    kind: str,
    summary: str,
    app: str,
    public_url: str = "",
) -> dict[str, Any]:
    """Build a Slack Block Kit or Teams Adaptive Card payload for a pending approval request."""
    link = f"{public_url.rstrip('/')}/approvals" if public_url else "/approvals"
    if provider == "teams":
        return {
            "type": "message",
            "attachments": [
                {
                    "contentType": "application/vnd.microsoft.card.adaptive",
                    "content": {
                        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                        "type": "AdaptiveCard",
                        "version": "1.4",
                        "body": [
                            {"type": "TextBlock", "text": f"Approval needed ({kind})", "weight": "Bolder", "size": "Medium"},
                            {"type": "TextBlock", "text": f"{summary} · App: {app} · Request: {req_id}", "wrap": True},
                        ],
                        "actions": [
                            {"type": "Action.Submit", "title": "Approve", "data": {"action": "approve", "target_id": req_id}},
                            {"type": "Action.Submit", "title": "Reject", "data": {"action": "reject", "target_id": req_id}},
                            {"type": "Action.OpenUrl", "title": "Open Approvals", "url": link},
                        ],
                    },
                }
            ],
        }
    return {
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Approval needed ({kind})*\n{summary}\nApp: `{app}` · Request: `{req_id}`"}},
            {
                "type": "actions",
                "elements": [
                    {"type": "button", "text": {"type": "plain_text", "text": "Approve"}, "style": "primary", "action_id": "approve", "value": req_id},
                    {"type": "button", "text": {"type": "plain_text", "text": "Reject"}, "style": "danger", "action_id": "reject", "value": req_id},
                    {"type": "button", "text": {"type": "plain_text", "text": "Open Approvals"}, "url": link},
                ],
            },
        ]
    }


def post_chat_card(
    settings: Any,
    payload: dict[str, Any],
    app: str | None = None,
    http_client: httpx.Client | None = None,
) -> bool:
    """Post a card to the configured ChatOps webhook when chatops_enabled is True."""
    if not getattr(settings, "chatops_enabled", False):
        return False
    secret_name = getattr(settings, "chatops_webhook_url_secret", "")
    url = ""
    if app and isinstance(getattr(settings, "chatops_channel_by_app", None), dict):
        url = settings.chatops_channel_by_app.get(app, "")
    if not url and secret_name:
        try:
            url = get_secret(secret_name)
        except Exception:  # noqa: BLE001
            url = ""
    if not url:
        logger.warning("ChatOps enabled but webhook URL is missing")
        return False
    try:
        client = http_client or make_client(settings=settings, timeout=5.0)
        resp = client.post(url, json=payload)
        return 200 <= resp.status_code < 300
    except Exception:  # noqa: BLE001
        logger.exception("ChatOps card post failed")
        return False


def post_chat_card_async(settings: Any, payload: dict[str, Any], app: str | None = None) -> None:
    """Post a card on a background thread so an API call or worker tick never waits on Slack/Teams."""
    if not getattr(settings, "chatops_enabled", False):
        return
    import threading

    threading.Thread(target=post_chat_card, args=(settings, payload, app), daemon=True, name="chatops-post").start()


def update_chat_card(
    response_url: str,
    message: str,
    http_client: httpx.Client | None = None,
) -> bool:
    """Update an existing Slack/Teams card via its response_url after an action completes."""
    if not response_url:
        return False
    try:
        client = http_client or make_client(timeout=5.0)
        resp = client.post(response_url, json={"replace_original": True, "text": message})
        return 200 <= resp.status_code < 300
    except Exception:  # noqa: BLE001
        logger.exception("ChatOps card update failed")
        return False
