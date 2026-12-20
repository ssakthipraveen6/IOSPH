"""Tests for Final Plan Phase A (A2 placeholders, A4 env filter, A6 no fake SLOs, A7 templates, A8 event intake, A9 audit chain)."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from sentinel.api.guardrails import verify_audit_chain
from sentinel.audit import AuditEvent, record
from sentinel.collect.pollers.s3 import poll_s3_bucket
from sentinel.collect.tls_cert import read_tls_cert_expiry
from sentinel.config import Settings
from sentinel.db import Base
from sentinel.inventory.models import AppFile, Component
from sentinel.itsm.models import ChangeRow
from sentinel.main import create_app
from sentinel.packs.base import resolve_targets
from sentinel.packs.jenkins.poller import JenkinsPack


@pytest.mark.parametrize("placeholder", ["FILL-host", "https://jenkins.example.internal", "changeme"])
def test_a2_placeholders_skipped_without_http(placeholder: str):
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        pack="jenkins",
        owner_group="devops",
        snow_ci="CI-JK",
        components=[Component(id="url", name="URL", kind="url", hosts=[placeholder], owner_group="devops")],
    )
    assert resolve_targets(app, lambda _s: "tok") == []
    assert read_tls_cert_expiry(placeholder) == (None, None)
    assert poll_s3_bucket(placeholder, "bkt", "us-east-1", "ak", "sk") == []


def test_a4_resolve_targets_env_filter_and_jenkins_single_url():
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        pack="jenkins",
        owner_group="devops",
        snow_ci="CI-JK",
        components=[
            Component(id="url", name="Prod", kind="url", hosts=["https://jk-prod.corp.local"], env="prod", owner_group="devops"),
            Component(id="stg-url", name="Stg", kind="url", hosts=["https://jk-stg.corp.local"], env="staging", owner_group="devops"),
        ],
    )
    prod_targets = resolve_targets(app, lambda _s: "tok", allowed_envs={"prod"})
    assert [t.id for t in prod_targets] == ["url"]
    stg_targets = resolve_targets(app, lambda _s: "tok", allowed_envs={"staging"})
    assert [t.id for t in stg_targets] == ["stg-url"]

    # Jenkins fallback must only pick id == "url", never "stg-url"
    called_urls: list[str] = []

    class FakeHttp:
        def get(self, url, **_kwargs):
            called_urls.append(url)
            class Resp:
                status_code = 200
                def raise_for_status(self): pass
                def json(self): return {"items": [], "computer": [], "busyExecutors": 0, "totalExecutors": 0}
            return Resp()

    JenkinsPack().poll(app, FakeHttp(), lambda _s: "tok")  # type: ignore[arg-type]
    assert called_urls
    assert all("jk-prod.corp.local" in u for u in called_urls)
    assert not any("jk-stg.corp.local" in u for u in called_urls)


def _sign(body: bytes, secret: str, ts: int) -> str:
    msg = f"{ts}.".encode("utf-8") + body
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def test_a6_a7_a8_api_contracts(tmp_path: Path, monkeypatch):
    inv_dir = tmp_path / "inv"
    inv_dir.mkdir()
    (inv_dir / "action-templates.yaml").write_text(
        "restart_svc:\n"
        "  title: Restart service\n"
        "  type: ssh\n"
        "  risk: normal\n"
        "  target: 'systemctl restart {service}'\n"
        "  params:\n"
        "    service: '^[a-z0-9-]+$'\n",
        encoding="utf-8",
    )
    (inv_dir / "apps").mkdir()
    (inv_dir / "apps" / "web.yaml").write_text(
        "schema: 2\n"
        "app: web\n"
        "name: Web\n"
        "owner_group: devops\n"
        "snow_ci: CI-WEB\n"
        "components:\n"
        "  - id: srv\n"
        "    kind: server\n"
        "    name: Web server\n"
        "    owner_group: devops\n"
        "    hosts: [web01.corp.local]\n"
        "    fix_actions: [restart-web, restart-bad]\n"
        "fix_actions:\n"
        "  - id: restart-web\n"
        "    title: Restart web\n"
        "    template: restart_svc\n"
        "    params: {service: nginx}\n"
        "  - id: restart-bad\n"
        "    title: Restart bad\n"
        "    template: restart_svc\n"
        "    params: {service: 'nginx;rm'}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SENTINEL_SECRET_WEBHOOK_JENKINS", "wh-secret-123")
    settings = Settings(
        environment="staging",
        directory="fake",
        secret_provider="env",
        database_url=f"sqlite:///{tmp_path / 'phase_a.db'}",
        inventory_dir=inv_dir,
    )
    with TestClient(create_app(settings=settings)) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        assert login.status_code == 200
        csrf = client.cookies.get("sentinel_csrf", "")
        headers = {"X-CSRF-Token": csrf} if csrf else {}

        # A6: SLOs must never return fake 100.0
        slos = client.get("/api/platform/slos").json()["slos"]
        api_slo = next(s for s in slos if s["id"] == "api_availability")
        assert api_slo["value"] is None
        assert api_slo["status"] == "unknown"

        # A7: a template on its own cannot be requested; a component action that references it can
        lone = client.post(
            "/api/actions/request",
            json={"component_id": "template/restart_svc", "action_id": "restart_svc"},
            headers=headers,
        )
        assert lone.status_code == 422

        bad = client.post(
            "/api/actions/request",
            json={"component_id": "web/srv", "action_id": "restart-bad"},
            headers=headers,
        )
        assert bad.status_code == 422

        ok = client.post(
            "/api/actions/request",
            json={"component_id": "web/srv", "action_id": "restart-web"},
            headers=headers,
        )
        assert ok.status_code == 200
        assert ok.json()["target"] == "systemctl restart nginx"

        cat = client.get("/api/actions/catalogue").json()["actions"]
        web = next(a for a in cat if a["component_id"] == "web/srv" and a["action_id"] == "restart-web")
        assert web["type"] == "ssh" and web["target"] == "systemctl restart nginx"
        assert not any(a["action_id"] == "restart-bad" for a in cat)
        assert next(a for a in cat if a["component_id"] == "template/restart_svc")["requestable"] is False

        # A8: unknown source -> 401
        r_unk = client.post(
            "/api/ingest/events",
            content=b"{}",
            headers={"X-Sentinel-Source": "evil", "X-Sentinel-Event-Id": "e1", "X-Sentinel-Timestamp": "1000", "X-Sentinel-Signature": "x"},
        )
        assert r_unk.status_code == 401

        # A8: missing event id -> 400
        r_no_id = client.post(
            "/api/ingest/events",
            content=b"{}",
            headers={"X-Sentinel-Source": "jenkins", "X-Sentinel-Timestamp": "1000", "X-Sentinel-Signature": "x"},
        )
        assert r_no_id.status_code == 400

        # A8: valid event accepted and idempotent
        now_ts = int(time.time())
        body = json.dumps({
            "kind": "deploy",
            "app": "jenkins",
            "ref": "build-42",
            "status": "success",
            "started_at": "2026-12-19T10:00:00Z",
            "actor": "ci-bot",
        }).encode("utf-8")
        sig = _sign(body, "wh-secret-123", now_ts)
        wh_headers = {
            "X-Sentinel-Source": "jenkins",
            "X-Sentinel-Event-Id": "evt-42",
            "X-Sentinel-Timestamp": str(now_ts),
            "X-Sentinel-Signature": sig,
        }
        r1 = client.post("/api/ingest/events", content=body, headers=wh_headers)
        assert r1.status_code == 200
        assert r1.json()["duplicate"] is False

        r2 = client.post("/api/ingest/events", content=body, headers=wh_headers)
        assert r2.status_code == 200
        assert r2.json()["duplicate"] is True

        # Visible in /api/changes
        changes = client.get("/api/changes").json()["changes"]
        assert any(c["number"] == "EVT-JENKINS-build-42" for c in changes)


def test_a9_audit_chain_unbroken(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'audit.db'}")
    Base.metadata.create_all(eng)
    SessionLocal = sessionmaker(bind=eng)
    with SessionLocal() as s:
        record(s, "alice", "setting.update", "a", {"k": 1})
        record(s, "bob", "setting.update", "b", {"k": 2})
        rows = list(s.scalars(select(AuditEvent).order_by(AuditEvent.id)).all())
        data = [
            {
                "actor": r.actor,
                "action": r.action,
                "target": r.target,
                "detail_json": json.dumps(r.detail or {}, sort_keys=True),
                "at": r.hashed_at or r.at.isoformat().replace("+00:00", "Z"),
                "prev_hash": r.prev_hash or "",
                "row_hash": r.row_hash or "",
            }
            for r in rows
        ]
        assert verify_audit_chain(data) is True
        data[0]["target"] = "tampered"
        assert verify_audit_chain(data) is False
