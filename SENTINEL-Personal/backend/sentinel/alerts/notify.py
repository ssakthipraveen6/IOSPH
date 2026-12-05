"""Email delivery for alerts, manager notices and reports.

Uses the standard library SMTP client against the internal relay. When SMTP is
not configured nothing is sent and a warning is logged; callers get False back
so they never report a notice as delivered when it was not.
"""

from email.message import EmailMessage
import logging
import smtplib
import ssl
from typing import Any

logger = logging.getLogger(__name__)

Attachment = tuple[str, bytes, str]  # (filename, data, "maintype/subtype")


def _default_settings() -> Any:
    from sentinel.config import Settings

    return Settings()


def send_email(
    settings: Any,
    subject: str,
    body: str,
    recipients: list[str],
    attachments: list[Attachment] | None = None,
    smtp_factory: Any = None,
) -> bool:
    """Send one email. Returns True only when the relay accepted it."""
    if not recipients:
        return False
    if not settings.smtp_host:
        logger.warning("SMTP not configured; email %r to %s was NOT sent", subject, recipients)
        return False

    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = subject
    msg.set_content(body)
    for filename, data, mime in attachments or []:
        maintype, _, subtype = mime.partition("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype or "octet-stream", filename=filename)

    try:
        with (smtp_factory or smtplib.SMTP)(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            if settings.smtp_starttls:
                ctx = ssl.create_default_context(cafile=settings.smtp_ca_bundle or None)
                smtp.starttls(context=ctx)
            if settings.smtp_user_secret:
                from sentinel.secrets import get_secret

                smtp.login(get_secret(settings.smtp_user_secret), get_secret(settings.smtp_password_secret))
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        logger.error("Email %r to %s failed: %s", subject, recipients, exc)
        return False
    logger.info("Email %r sent to %s", subject, recipients)
    return True


def send(alert: Any, recipients: list[str], settings: Any = None) -> bool:
    """Send an alert notification email."""
    if not recipients:
        return False
    settings = settings or _default_settings()
    state = "RESOLVED" if getattr(alert, "ended_at", None) else "FIRING"
    subject = f"[SENTINEL {alert.severity.upper()} {state}] {alert.component_id}: {alert.rule_id}"
    body = (
        f"Rule: {alert.rule_id}\n"
        f"Component: {alert.component_id}\n"
        f"Severity: {alert.severity}\n"
        f"Started: {alert.started_at.isoformat()}\n"
        f"Ended: {alert.ended_at.isoformat() if alert.ended_at else '-'}\n"
        f"Last value: {alert.last_value if alert.last_value is not None else 'no_data'}\n"
    )
    return send_email(settings, subject, body, recipients)
