"""Team subscriptions: follow apps, daily digest email."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sentinel.correlate.engine import ProblemRow
from sentinel.db import Base
from sentinel.itsm.models import ChangeRow
from sentinel.subscriptions import SubscriptionRow, build_digest, recipients_by_email, set_subscription
from tests.api.test_env_toggle import _app
from tests.api.test_validation2_fixes import _auth_client
from tests.jobs.test_registry import _make_ctx


def test_follow_and_unfollow_through_the_api(tmp_path, monkeypatch):
    c = _auth_client(_app(tmp_path, monkeypatch))
    c.cookies.set("sentinel_csrf", "t")
    PROD = {"X-Sentinel-Env": "prod", "X-CSRF-Token": "t"}
    assert c.get("/api/subscriptions", headers=PROD).json() == {"email": "", "apps": [], "digest_at_utc": "03:00"}
    r = c.put("/api/subscriptions", json={"email": "sre@example.com", "apps": ["jenkins", "bitbucket", "jenkins"]}, headers=PROD)
    assert r.status_code == 200
    assert r.json()["apps"] == ["bitbucket", "jenkins"]
    assert c.get("/api/subscriptions", headers=PROD).json()["email"] == "sre@example.com"
    # unknown app, bad email
    assert c.put("/api/subscriptions", json={"email": "sre@example.com", "apps": ["nope"]}, headers=PROD).status_code == 422
    assert c.put("/api/subscriptions", json={"email": "not-an-email", "apps": ["jenkins"]}, headers=PROD).status_code == 422
    # unfollow everything
    r = c.put("/api/subscriptions", json={"email": "", "apps": []}, headers=PROD)
    assert r.json() == {"email": "", "apps": [], "digest_at_utc": "03:00"}
    audit = c.get("/api/audit", headers=PROD).json()
    assert any(e.get("action") == "subscriptions.update" for e in audit.get("events", audit.get("items", [])))


def test_each_person_only_changes_their_own(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/s.db")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as s:
        set_subscription(s, "ann", "ann@example.com", ["jenkins"], now)
        set_subscription(s, "bob", "BOB@example.com", ["jenkins", "bitbucket"], now)
        set_subscription(s, "bob2", "bob@example.com", ["artifactory", "gone-app"], now)
        set_subscription(s, "ann", "ann@example.com", ["sonarqube"], now)
        assert {(r.username, r.app) for r in s.query(SubscriptionRow).all()} == {
            ("ann", "sonarqube"), ("bob", "jenkins"), ("bob", "bitbucket"), ("bob2", "artifactory"), ("bob2", "gone-app"),
        }
        # one email per address; apps no longer in the inventory are left out
        assert recipients_by_email(s, {"jenkins", "bitbucket", "artifactory", "sonarqube"}) == {
            "ann@example.com": ["sonarqube"],
            "bob@example.com": ["artifactory", "bitbucket", "jenkins"],
        }


def test_digest_lists_status_problems_changes_and_links(tmp_path):
    ctx, _ = _make_ctx(tmp_path)
    inv = ctx.inventory_store.current
    engine = create_engine(f"sqlite:///{tmp_path}/d.db")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as s:
        s.add(ProblemRow(id="p-1", status="open", root="jenkins/db", layer="database", confidence=0.9,
                         started_at=now - timedelta(hours=1), affected_apps=["jenkins"], at_risk_apps=[],
                         affected_components=["jenkins/db"], folded_alerts=2))
        s.add(ChangeRow(number="CHG9", ci="CI-JNK-CTL-01", short_description="Upgrade plugins", state="scheduled",
                        planned_start=now + timedelta(hours=5)))
        s.commit()
        text = build_digest(s, inv, {}, ["jenkins"], now, "https://sentinel.example")
    assert "== " in text and "Jenkins" in text
    assert "Open problems: 1" in text and "https://sentinel.example/problems?problem=p-1" in text
    assert "Planned in the next 24 h: 1" in text and "CHG9: Upgrade plugins" in text
    assert "https://sentinel.example/apps/jenkins" in text


def test_digest_job_sends_one_email_per_person(tmp_path, monkeypatch):
    ctx, written = _make_ctx(tmp_path, smtp_host="smtp.example")
    engine = create_engine(f"sqlite:///{tmp_path}/j.db")
    Base.metadata.create_all(engine)
    ctx.engine = engine
    now = datetime.now(timezone.utc)
    with Session(engine) as s:
        set_subscription(s, "ann", "ann@example.com", ["jenkins"], now)
    sent: list[tuple[str, list[str]]] = []
    monkeypatch.setattr("sentinel.alerts.notify.send_email", lambda settings, subject, body, rcpt, **kw: sent.append((subject, rcpt)) or True)
    from sentinel.jobs.registry import _digest

    _digest(ctx)
    assert sent == [("SENTINEL daily digest: 1 app(s)", ["ann@example.com"])]


def test_digest_job_without_smtp_marks_not_configured(tmp_path):
    ctx, written = _make_ctx(tmp_path)
    engine = create_engine(f"sqlite:///{tmp_path}/n.db")
    Base.metadata.create_all(engine)
    ctx.engine = engine
    with Session(engine) as s:
        set_subscription(s, "ann", "ann@example.com", ["jenkins"], datetime.now(timezone.utc))
    from sentinel.jobs.registry import _digest

    _digest(ctx)
    assert any(x.labels.get("job") == "digest" and x.labels.get("state") == "not_configured" for x in written)


def test_digest_is_scheduled_daily_at_0300_utc():
    from datetime import time as dt_time

    from sentinel.jobs.registry import default_jobs

    job = next(j for j in default_jobs() if j.name == "digest")
    assert (job.every_s, job.at_utc) == (86400, dt_time(3, 0))
