from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.correlate.rootcause import RankedCause, build_diagnosis_evidence, rank
from sentinel.db import Base
from sentinel.inventory.depmap import build_dependency_map
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import ChangeRow
from sentinel.main import create_app
from sentinel.predict.store import AnomalyRow

ROOT = Path(__file__).parents[3]


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-admins"])


def test_rootcause_ranks_earliest_downstream_first():
    inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory
    dep = build_dependency_map(inv)
    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)

    # NAS / host anomaly started 6 minutes before app anomaly
    a_host = AnomalyRow(
        id="a1",
        app="demo-jenkins",
        signal="host.disk_busy",
        family="resource",
        entity_kind="host",
        entity="demo-jnk-ctl-01",
        detector="spike",
        started=now - timedelta(minutes=8),
        last_seen=now,
        peak_score=7.5,
        confidence="medium",
        message="disk busy",
    )
    a_app = AnomalyRow(
        id="a2",
        app="demo-jenkins",
        signal="url.total_time",
        family="slowness",
        entity_kind="url",
        entity="demo-jenkins/ui",
        detector="spike",
        started=now - timedelta(minutes=2),
        last_seen=now,
        peak_score=5.0,
        confidence="medium",
        message="slow",
    )
    ranked = rank("app:demo-jenkins", dep, [a_host, a_app], [])
    assert len(ranked) >= 1
    assert ranked[0].node == "host:demo-jnk-ctl-01"
    assert "6 min before" in ranked[0].evidence


def test_anomalies_api_explain_verdict_tuning_and_change_impact(tmp_path):
    db_path = tmp_path / "anom_api.db"
    settings = Settings(
        environment="staging",
        demo_env=True,
        inventory_dir=ROOT / "fixtures/inventory-example",
        demo_inventory_dir=ROOT / "fixtures/inventory-demo",
        database_url=f"sqlite:///{db_path}",
        ui_dist_dir=tmp_path / "no-ui",
        api_metrics_push=False,
    )
    app = create_app(settings=settings, directory=_FakeDir())

    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)
    with Session(engine) as s:
        for i in range(1, 4):
            s.add(
                AnomalyRow(
                    id=f"anom-{i}",
                    app="demo-jenkins",
                    signal="host.cpu",
                    family="resource",
                    entity_kind="host",
                    entity="demo-jnk-ctl-01",
                    detector="spike",
                    started=now - timedelta(minutes=10 * i),
                    last_seen=now,
                    peak_score=6.0,
                    confidence="medium",
                    message="CPU spike",
                )
            )
        s.add(
            ChangeRow(
                number="DEMO-CHG-900",
                ci="DEMO-CI-JNK-CTL-1",
                short_description="Jenkins plugin upgrade",
                state="Closed",
                planned_start=now - timedelta(minutes=30),
                planned_end=now,
            )
        )
        s.commit()

    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    csrf = c.cookies.get("sentinel_csrf", "")
    post_hdr = {"X-CSRF-Token": csrf}

    lst = c.get("/api/anomalies", headers={"X-Sentinel-Env": "stg_demo"}).json()["anomalies"]
    assert len(lst) == 3

    exp = c.get("/api/anomalies/anom-1/explain", headers={"X-Sentinel-Env": "stg_demo"}).json()
    assert exp["ai_configured"] is False
    assert "root_causes" in exp

    # 3 not_anomaly verdicts raise threshold by +0.5
    for i in range(1, 4):
        resp = c.post(f"/api/anomalies/anom-{i}/verdict", json={"verdict": "not_anomaly"}, headers=post_hdr)
        assert resp.status_code == 200, resp.text
        vr = resp.json()
    assert vr["z_bump"] == 0.5
    tuning = c.get("/api/anomalies/tuning").json()["overrides"]
    assert tuning["demo-jenkins/host.cpu"] == 0.5

    imp = c.get("/api/changes/DEMO-CHG-900/impact").json()
    assert imp["number"] == "DEMO-CHG-900"
    assert "before" in imp and "after" in imp


def test_build_diagnosis_evidence_confidence_levels_and_gaps():
    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)

    # None candidate -> low confidence with data gap
    empty = build_diagnosis_evidence(None, deps_normal=("db-01",), deps_unknown=("nas-01",))
    assert empty["confidence"] == "low"
    assert empty["evidence"] == []
    assert any("db-01" in x for x in empty["counter_evidence"])
    assert any("nas-01" in x for x in empty["data_gaps"])
    assert any("No anomalous candidate" in x for x in empty["data_gaps"])

    # High confidence: evidence + 2 signals + change + score >= 5.0
    high_cand = RankedCause(
        node="host:ctl-01",
        score=7.5,
        first_anomaly_at=now - timedelta(minutes=8),
        signals=["host.cpu", "host.disk_busy"],
        change="CHG-123",
        evidence="host.cpu on ctl-01 started 11:52, 8 min before app near change CHG-123",
    )
    high = build_diagnosis_evidence(high_cand, deps_normal=("vip-01",))
    assert high["confidence"] == "high"
    assert len(high["evidence"]) == 3
    assert any("CHG-123" in x for x in high["evidence"])
    assert any("vip-01" in x for x in high["counter_evidence"])
    assert high["data_gaps"] == []

    # Medium confidence: single signal + evidence + low score, no change
    med_cand = RankedCause(
        node="host:ctl-02",
        score=2.5,
        first_anomaly_at=now - timedelta(minutes=2),
        signals=["host.cpu"],
        change=None,
        evidence="host.cpu on ctl-02 at 11:58 (score 5.0)",
    )
    med = build_diagnosis_evidence(med_cand)
    assert med["confidence"] == "medium"

    # Unknown deps degrade confidence from medium -> low
    degraded = build_diagnosis_evidence(med_cand, deps_unknown=("nas-01", "avi-01"))
    assert degraded["confidence"] == "low"
    assert len(degraded["data_gaps"]) == 2
