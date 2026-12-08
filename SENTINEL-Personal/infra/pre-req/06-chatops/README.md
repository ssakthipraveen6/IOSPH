# 06. ChatOps: Slack or Microsoft Teams buttons (optional)

SENTINEL can post two kinds of cards to a chat channel:

- **Critical alerts** (firing, not in maintenance) with an **Acknowledge** button.
- **New approval requests** (fix actions from the Fix actions page, incidents drafted by correlation)
  with **Approve** and **Reject** buttons.

A button press comes back to `POST <SENTINEL_PUBLIC_URL>/api/chatops/callback`. SENTINEL checks the
signature, looks the person up in AD (same groups and roles as a web sign-in), and runs the **same
approval code as the Approvals page**: no self-approval, operator then manager, two different people,
business-hours and dual-approval rules, manager notice, and the two ServiceNow incidents once fully
approved. Emergency override stays on the web page only. Every press is in the audit log
(`chatops.request.approve`, `chatops.request.reject`, `chatops.alert.acknowledge`,
`chatops.callback.rejected`, `chatops.callback.refused`).

ChatOps is **off** until `SENTINEL_CHATOPS_ENABLED=true`. While off, nothing is posted and the
callback answers 404.

## Settings (`config/sentinel.env`, see `docs/rollout/production-readiness-map.md` for the line numbers)

| Key | Put here |
| --- | --- |
| `SENTINEL_CHATOPS_ENABLED` | `true` |
| `SENTINEL_CHATOPS_PROVIDER` | `slack` or `teams` |
| `SENTINEL_CHATOPS_WEBHOOK_URL_SECRET` | CyberArk object holding the incoming-webhook URL (entry `chatops-webhook-url` in `config/secrets.yaml`) |
| `SENTINEL_CHATOPS_SIGNING_SECRET` | CyberArk object holding the Slack signing secret, or the Teams outgoing-webhook key (base64, as Teams shows it) |
| `SENTINEL_CHATOPS_CHANNEL_BY_APP` | Optional: `{"jenkins":"https://…"}` sends one app's cards to its own channel webhook |

`SENTINEL_PUBLIC_URL` must be set: the cards' "Open" links use it.

## Slack

1. Create a Slack app in your workspace (or ask the Slack admins).
2. **Incoming Webhooks**: turn on, add one to the channel, copy the URL into CyberArk (`chatops-webhook-url`).
3. **Interactivity & Shortcuts**: turn on, Request URL = `https://<SENTINEL_PUBLIC_URL>/api/chatops/callback`.
4. **Basic Information → Signing Secret**: copy into CyberArk (`chatops-signing-secret`).
5. People are matched by their Slack **username**, which must equal their AD account name
   (`jdoe`), or by e-mail when Slack sends it. Anyone not in a SENTINEL AD group is refused.

## Microsoft Teams

Teams shows the cards through an **incoming webhook** (Workflows / Connector) on the channel:
put its URL in CyberArk (`chatops-webhook-url`).

Teams does **not** send an Adaptive Card button press to a plain webhook. To make **Approve / Reject /
Acknowledge** work in Teams, one of these must forward the press to SENTINEL:

- a **Teams bot** (Azure Bot registration) that forwards the `Action.Submit` activity, or
- a **Power Automate** flow ("When someone responds to an adaptive card") that does an HTTP POST.

Either one posts the Activity JSON (`from.userPrincipalName` and `value: {"action", "target_id"}`) to
`https://<SENTINEL_PUBLIC_URL>/api/chatops/callback` with header
`Authorization: HMAC <base64 HMAC-SHA256 of the body>` using the key in `chatops-signing-secret`.
Without a bot or flow, Teams users still get the cards and the **Open** button to the SENTINEL page.

## Network

Slack (cloud) or the Teams bot / Power Automate must reach the callback URL. If SENTINEL is only on the
internal network, publish just `/api/chatops/callback` through your reverse proxy / Avi with an
allow-list for Slack or Microsoft egress ranges. Outbound, the SENTINEL VMs must reach the webhook
URL (through `HTTPS_PROXY` if you use one).

## Check it

```powershell
# On a SENTINEL VM, after setting the keys and restarting sentinel-api and sentinel-worker:
..\venv\Scripts\python.exe -m sentinel.cli setup-check   # CHATOPS secrets resolve
```

Then request a fix action on STG: a card arrives; press **Approve** as an operator, then as a manager
(a different person). The Approvals page and the audit log show both approvals.
