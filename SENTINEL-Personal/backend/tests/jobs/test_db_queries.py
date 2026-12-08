from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.db import Base
from sentinel.jobs.db_jobs import DbQueryStatRow, compute_deltas
from sentinel.main import create_app
from sentinel.stores.metrics import MetricsClient

ROOT = Path(__file__).parents[3]


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-admins"])


def test_compute_deltas_and_counter_reset():
    prev = {"q1": (10, 100.0, 50, 5), "q2": (200, 500.0, 100, 10)}
    current = [
        ("q1", "SELECT 1", 25, 250.0, 80, 7),
        ("q2", "SELECT 2", 5, 10.0, 2, 0),  # counter reset -> skipped
        ("q3", "SELECT 3", 10, 40.0, 10, 1),  # brand new -> recorded in next_prev only
    ]
    deltas, next_prev = compute_deltas(prev, current, top_n=50)
    assert len(deltas) == 1
    assert deltas[0].queryid == "q1"
    assert deltas[0].calls == 15
    assert deltas[0].total_ms == 150.0
    assert deltas[0].mean_ms == 10.0
    assert "q3" in next_prev


def test_step3_endpoints_series_processes_and_db_queries(tmp_path):
    db_path = tmp_path / "step3.db"

    def handler(req: httpx.Request) -> httpx.Response:
        if "/api/v1/status/tsdb" in req.url.path:
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {
                        "seriesCountByMetricName": [
                            {"name": "system_cpu_utilization_ratio", "value": 1200},
                            {"name": "process_memory_usage", "value": 400},
                            {"name": "jvm_memory_used_bytes", "value": 150},
                            {"name": "postgresql_backends", "value": 80},
                        ]
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "result": [
                        {
                            "metric": {"process_executable_name": "java", "process_owner": "jenkins"},
                            "value": [1764400000, "42.5"],
                            "values": [[1764400000, "42.5"]],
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
        series_budget=2000,
        api_metrics_push=False,
    )
    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)))
    app = create_app(settings=settings, directory=_FakeDir(), metrics=metrics)

    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(
            DbQueryStatRow(
                id="dbq-1",
                component_id="demo-jenkins/db",
                app="demo-jenkins",
                queryid="999",
                query_text="SELECT * FROM builds",
                bucket=datetime.now(timezone.utc),
                calls=42,
                total_ms=840.0,
                mean_ms=20.0,
                rows_returned=100,
                shared_blks_read=4,
            )
        )
        s.commit()

    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})

    ser = c.get("/api/platform/series").json()
    assert ser["total"] == 1830
    assert ser["warning"] is True
    assert ser["families"]["host"] == 1200
    assert ser["families"]["process"] == 400

    procs = c.get("/api/hosts/demo-jnk-ctl-01/processes").json()
    assert procs["processes"][0]["name"] == "java"

    qres = c.get("/api/databases/demo-jenkins/db/queries", headers={"X-Sentinel-Env": "stg_demo"}).json()
    assert qres["queries"][0]["queryid"] == "999"
