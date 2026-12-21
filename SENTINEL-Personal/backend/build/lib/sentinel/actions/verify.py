"""Recovery check after a fix action (final plan E2.1).

When a fix action with ``verify:`` finishes with state ``done``, the request's subject gets
``verify: {state: pending, expr, deadline}``. The worker job ``verify_fix_runs`` runs the query
every minute until it shows recovery (``verified``) or the deadline passes (``not_recovered``).
If VictoriaMetrics cannot be asked until the deadline, the result is ``unknown``, never
``verified``. ``not_recovered`` and ``unknown`` are written to the audit log and e-mailed to
``SENTINEL_MANAGER_EMAILS``.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import logging
import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

PENDING = "pending"
VERIFIED = "verified"
NOT_RECOVERED = "not_recovered"
UNKNOWN = "unknown"


def pending_verify(action: Any, ended: datetime) -> dict[str, Any] | None:
    """The ``verify`` entry stored on the request when a run ends ``done``; None without ``verify:``."""
    v = getattr(action, "verify", None)
    if v is None:
        return None
    return {
        "state": PENDING,
        "expr": v.expr,
        "within_minutes": v.within_minutes,
        "started_at": ended.isoformat(),
        "deadline": (ended + timedelta(minutes=v.within_minutes)).isoformat(),
    }


def is_recovered(samples: list[Any]) -> bool:
    """At least one series, and every value non-zero and a real number."""
    if not samples:
        return False
    for s in samples:
        v = getattr(s, "value", None)
        if v is None or (isinstance(v, float) and math.isnan(v)) or v == 0:
            return False
    return True


def check_pending(engine: Any, metrics: Any, settings: Any, now: datetime, notify: Any = None) -> list[tuple[str, str]]:
    """Check every pending recovery; returns (request_id, new state) for the ones that finished."""
    from sentinel.approvals.requests import RequestRow
    from sentinel.audit import record

    finished: list[tuple[str, str]] = []
    since = now - timedelta(days=2)
    with Session(engine) as s:
        rows = s.scalars(
            select(RequestRow).where(
                RequestRow.kind == "fix_action",
                RequestRow.state == "done",
                RequestRow.created_at >= since,
            )
        ).all()
        for row in rows:
            subj = dict(row.subject or {})
            if not isinstance(subj.get("verify"), dict) or subj["verify"].get("state") != PENDING:
                continue
            v = dict(subj["verify"])  # a new object, so the JSON column is seen as changed
            try:
                deadline = datetime.fromisoformat(str(v.get("deadline")))
            except ValueError:
                continue
            state: str | None = None
            detail = ""
            if metrics is None:
                err = "VictoriaMetrics is not configured"
            else:
                try:
                    samples = metrics.instant(str(v.get("expr") or ""))
                    err = ""
                    if is_recovered(samples):
                        state = VERIFIED
                except Exception as exc:  # noqa: BLE001 - keep checking other requests
                    err = f"query failed: {exc}"
            if state is None and now >= deadline:
                if err and not v.get("ever_queried"):
                    state, detail = UNKNOWN, err
                else:
                    state, detail = NOT_RECOVERED, f"not recovered within {v.get('within_minutes')} min"
            if state is None:
                if not err and not v.get("ever_queried"):
                    v["ever_queried"] = True
                    subj["verify"] = v
                    row.subject = subj
                    s.commit()
                continue
            v.update({"state": state, "checked_at": now.isoformat(), "detail": detail})
            v.pop("ever_queried", None)
            subj["verify"] = v
            row.subject = subj
            s.commit()
            cid = str(subj.get("component_id", ""))
            record(s, "system", "fix_action.verify", cid, {"request_id": row.id, "state": state, "expr": v.get("expr"), "detail": detail})
            finished.append((row.id, state))
            if state != VERIFIED:
                _notify(settings, row.id, cid, str(subj.get("action_id", "")), state, detail, notify)
    return finished


def _notify(settings: Any, req_id: str, cid: str, action_id: str, state: str, detail: str, notify: Any) -> None:
    recipients = list(getattr(settings, "manager_emails", None) or [])
    if not recipients:
        logger.warning("Fix %s on %s: %s (%s); manager_emails is empty, no e-mail sent", action_id, cid, state, detail)
        return
    if notify is None:
        from sentinel.alerts.notify import send_email as notify
    word = "did not recover" if state == NOT_RECOVERED else "could not be checked"
    body = (
        f"The fix '{action_id}' on {cid} ran, but the service {word}.\n"
        f"Detail: {detail}\nRequest: {req_id}\n\nOpen SENTINEL > Approvals to see the run output."
    )
    notify(settings, f"SENTINEL: fix {action_id} on {cid} {word}", body, recipients)
