"""Email is really handed to the SMTP relay, and never claimed as sent when it was not."""

from datetime import datetime, timezone
import smtplib

from sentinel.alerts.engine import Alert
from sentinel.alerts.notify import send, send_email
from sentinel.config import Settings


class FakeSMTP:
    sent: list = []
    fail = False

    def __init__(self, host, port, timeout):
        self.host, self.port = host, port
        self.tls = False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context):
        self.tls = True

    def send_message(self, msg):
        if FakeSMTP.fail:
            raise smtplib.SMTPRecipientsRefused({})
        FakeSMTP.sent.append((self.host, self.port, self.tls, msg))


def _alert():
    return Alert(
        id="a1",
        rule_id="jnk-blocked",
        component_id="jenkins/controller-1",
        started_at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
        ended_at=None,
        severity="critical",
        last_value=12.0,
    )


def test_not_configured_returns_false_and_sends_nothing():
    FakeSMTP.sent = []
    assert send_email(Settings(smtp_host=""), "s", "b", ["x@corp"], smtp_factory=FakeSMTP) is False
    assert FakeSMTP.sent == []


def test_send_email_uses_relay_starttls_and_attachment():
    FakeSMTP.sent, FakeSMTP.fail = [], False
    st = Settings(smtp_host="relay.corp", smtp_port=587, smtp_starttls=True)
    ok = send_email(st, "Report", "see attached", ["m@corp"], [("r.html", b"<h1>x</h1>", "text/html")], smtp_factory=FakeSMTP)
    assert ok is True
    host, port, tls, msg = FakeSMTP.sent[0]
    assert (host, port, tls) == ("relay.corp", 587, True)
    assert msg["To"] == "m@corp" and msg["From"] == st.smtp_from
    assert [p.get_filename() for p in msg.iter_attachments()] == ["r.html"]


def test_relay_failure_returns_false():
    FakeSMTP.sent, FakeSMTP.fail = [], True
    try:
        assert send_email(Settings(smtp_host="relay.corp"), "s", "b", ["x@corp"], smtp_factory=FakeSMTP) is False
    finally:
        FakeSMTP.fail = False


def test_alert_send_builds_subject(monkeypatch):
    FakeSMTP.sent = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    assert send(_alert(), ["oncall@corp"], settings=Settings(smtp_host="relay.corp")) is True
    assert FakeSMTP.sent[0][3]["Subject"] == "[SENTINEL CRITICAL FIRING] jenkins/controller-1: jnk-blocked"
