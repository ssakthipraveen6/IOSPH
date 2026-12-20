"""Tests for R14 alert noise flag, audit before/after diff, and leadership alert quality."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from sentinel.alerts.engine import AlertRow
from sentinel.audit import AuditEvent
from sentinel.config import Settings
from sentinel.db import Base
from sentinel.main import create_app


def _make_app(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'noise.db'}"
    eng = create_engine(db_url)
    Base.metadata.create_all(eng)
    SessionLocal = sessionmaker(bind=eng)
    now = datetime.now(timezone.utc)
    with SessionLocal() as s:
        s.add(AlertRow(id="a1", rule_id="r1", component_id="jenkins/url", started_at=now, severity="warning"))
        s.add(AlertRow(id="a2", rule_id="r2", component_id="jenkins/url", started_at=now, severity="critical"))
        s.commit()
    settings = Settings(
        environment="staging",
        directory="fake",
        secret_provider="env",
        database_url=db_url,
        inventory_dir=Path("../fixtures/inventory-example"),
    )
    return create_app(settings=settings), SessionLocal


def test_ack_as_noise_records_diff_and_updates_leadership(tmp_path: Path):
    app, SessionLocal = _make_app(tmp_path)
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        assert login.status_code == 200
        csrf = client.cookies.get("sentinel_csrf", "")
        headers = {"X-CSRF-Token": csrf} if csrf else {}

        r = client.post("/api/inbox/a1/ack?noise=true", headers=headers)
        assert r.status_code == 200
        assert r.json()["noise"] is True

        r_lead = client.get("/api/leadership?days=30")
        assert r_lead.status_code == 200
        aq = r_lead.json()["alert_quality"]
        assert aq["total_alerts"] == 2
        assert aq["noise_alerts"] == 1
        assert aq["precision_pct"] == 50.0

    with SessionLocal() as s:
        ev = s.scalars(select(AuditEvent).where(AuditEvent.action == "alert.ack", AuditEvent.target == "a1")).first()
        assert ev is not None
        assert ev.detail["before"]["noise"] is False
        assert ev.detail["after"]["noise"] is True
