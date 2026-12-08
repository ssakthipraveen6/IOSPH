from datetime import datetime, timezone
import hashlib
import hmac
from pathlib import Path
import time

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertRow
from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.correlate.engine import ProblemRow
from sentinel.db import Base
from sentinel.inventory.action_templates import expand_template, load_action_templates
from sentinel.main import create_app
from sentinel.notify.chatops import handle_chatops_action, verify_chatops_signature
from sentinel.security.scan import CveFindingRow
from sentinel.stores.metrics import MetricsClient

ROOT = Path(__file__).parents[2]


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-admins"])


def test_action_templates_expand_and_reject_unsafe():
    tpls = load_action_templates(ROOT / "fixtures/inventory-example" / "action-templates.yaml")
    res = expand_template("restart_systemd_unit", {"unit": "jenkins.service"}, tpls)
    assert res["type"] == "ssh"
    assert res["target"] == "restart_systemd.sh jenkins.service"
    assert len(res["steps"]) == 3

    with pytest.raises(ValueError, match="Unsafe"):
        expand_template("restart_systemd_unit", {"unit": "jenkins; rm -rf /"}, tpls)


def test_chatops_signature_and_acknowledge(tmp_path):
    secret = "chatops-secret"
    ts = str(int(time.time()))
    body = b'{"action":"acknowledge"}'
    sig = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()
    assert verify_chatops_signature(secret, ts, body, sig) is True
    assert verify_chatops_signature(secret, ts, body, "v0=bad") is False

    engine = create_engine(f"sqlite:///{tmp_path / 'chatops.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(
            AlertRow(
                id="al-1",
                rule_id="r1",
                component_id="demo-jenkins/controller-1",
                started_at=datetime.now(timezone.utc),
                severity="critical",
            )
        )
        s.commit()
        out = handle_chatops_action(s, "oncall-user", "acknowledge", "al-1")
        assert out["ok"] is True
        row = s.get(AlertRow, "al-1")
        assert row is not None and row.acknowledged_by == "oncall-user"


def test_step6_to_8_endpoints(tmp_path):
    db_path = tmp_path / "p17.db"

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "result": [
                        {
                            "metric": {"sentinel_app": "demo-jenkins"},
                            "value": [1764400000, "2.5"],
                            "values": [[1764400000, "2.5"], [1764400300, "0.1"]],
                        }
                    ]
                },
            },
        )

    settings = Settings(
        environment="staging",
        demo_env=True,
        inventory_dir=ROOT / "fixtures/inventory-example",
        demo_inventory_dir=ROOT / "fixtures/inventory-demo",
        database_url=f"sqlite:///{db_path}",
        ui_dist_dir=tmp_path / "no-ui",
        api_metrics_push=False,
    )
    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)))
    app = create_app(settings=settings, directory=_FakeDir(), metrics=metrics)

    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as s:
        s.add(
            ProblemRow(
                id="demo-prob-p17",
                status="open",
                root="demo-jenkins/controller-1",
                layer="app",
                confidence=0.9,
                candidates=[{"component_id": "demo-jenkins/controller-1", "score": 8.0, "reasons": ["CPU spike"]}],
                affected_components=["demo-jenkins/controller-1"],
                affected_apps=["demo-jenkins"],
                at_risk_apps=[],
                started_at=now,
                alerts=[],
                folded_alerts=1,
            )
        )
        s.add(
            CveFindingRow(
                id="cve-vip",
                host="demo-jnk-ctl-01",
                app="demo-jenkins",
                package="openssl",
                installed="3.0.7",
                fixed="3.0.13",
                cve="CVE-2026-9999",
                severity="CRITICAL",
                cvss=9.8,
                first_seen=now,
                last_seen=now,
            )
        )
        s.commit()

    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    hdr = {"X-Sentinel-Env": "stg_demo", "X-CSRF-Token": c.cookies.get("sentinel_csrf", "")}

    emap = c.get("/api/estate/map", headers=hdr)
    assert emap.status_code == 200
    assert len(emap.json()["apps"]) == 10

    ent = c.get("/api/entity/app/demo-jenkins", headers=hdr)
    assert ent.status_code == 200
    assert "anomalies" in ent.json()["tabs"]

    val = c.post("/api/collectors/config/validate", json={"yaml": "receivers:\n  otlp: {}\nservice:\n  pipelines:\n    metrics: {}"}, headers=hdr)
    assert val.json()["valid"] is True

    roll = c.post("/api/collectors/rollout", json={"app": "demo-jenkins", "size_pct": 50}, headers=hdr)
    assert len(roll.json()["waves"]) >= 1

    bt = c.post("/api/alerts/rules/backtest", json={"query": "up", "op": ">", "threshold": 1.0}, headers=hdr)
    assert bt.json()["fire_count"] == 1

    sec = c.get("/api/security", headers=hdr).json()
    assert sec["findings"][0]["reachable"] is True
    assert sec["findings"][0]["exposure"] == "vip"

    pir = c.get("/api/problems/demo-prob-p17/pir", headers=hdr).json()
    assert "# Post-Incident Review:" in pir["markdown"]
