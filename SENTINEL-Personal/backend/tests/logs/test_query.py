from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.db import Base
from sentinel.demo.logs import DemoLogStore
from sentinel.inventory.models import LogField
from sentinel.logs.query import QueryParseError, compile_clickhouse, eval_demo, extract_fields_from_line, parse_query
from sentinel.main import create_app
from sentinel.stores.logs import LogLine

ROOT = Path(__file__).parents[3]


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-admins"])


def test_query_parser_compiler_and_injection_safety():
    ast = parse_query('level:ERROR -"healthcheck" (app:jenkins OR app:artifactory) | stats count() by bin(5m)')
    sql, params, kind = compile_clickhouse(ast, "Timestamp >= {start:DateTime64(3)}", {"start": datetime.now(timezone.utc)})
    assert kind == "series"
    assert "SETTINGS max_execution_time=30" in sql
    assert "healthcheck" in params.values()

    # Injection attempt stays in params, never interpolated into SQL
    inj = parse_query("message:\"foo'; DROP TABLE otel_logs; --\" | top 5 host")
    sql2, params2, kind2 = compile_clickhouse(inj, "1=1", {})
    assert kind2 == "table"
    assert "DROP TABLE" not in sql2
    assert any("DROP TABLE" in str(v) for v in params2.values())

    with pytest.raises(QueryParseError) as ei:
        parse_query("level:ERROR | boguscmd foo")
    assert ei.value.pos > 0


def test_eval_demo_and_field_extraction():
    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    lines = [
        LogLine(at=now, app="demo-jenkins", component="demo-jenkins/c1", host="h1", level="ERROR", message="OutOfMemoryError", attributes={"duration_ms": "140"}),
        LogLine(at=now, app="demo-jenkins", component="demo-jenkins/c1", host="h2", level="INFO", message="OK", attributes={"duration_ms": "12"}),
    ]
    res = eval_demo(parse_query("level:ERROR | top 5 host"), lines)
    assert res["kind"] == "table"
    assert res["rows"] == [{"value": "h1", "count": 1}]

    extracted = extract_fields_from_line(
        'status=502 user="alice" latency=140ms',
        [LogField(name="status", kind="kv"), LogField(name="latency", kind="regex", pattern=r"latency=(\d+)ms")],
    )
    assert extracted == {"status": "502", "latency": "140"}


def test_logs_query_saved_tail_context_and_rules_endpoints(tmp_path):
    db_path = tmp_path / "logs_api.db"
    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)

    settings = Settings(
        environment="staging",
        demo_env=True,
        inventory_dir=ROOT / "fixtures/inventory-example",
        demo_inventory_dir=ROOT / "fixtures/inventory-demo",
        database_url=f"sqlite:///{db_path}",
        ui_dist_dir=tmp_path / "no-ui",
        api_metrics_push=False,
    )
    app = create_app(settings=settings, directory=_FakeDir(), log_store=DemoLogStore(ROOT / "fixtures/inventory-demo"))
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    hdr = {"X-Sentinel-Env": "stg_demo", "X-CSRF-Token": c.cookies.get("sentinel_csrf", "")}

    qres = c.post("/api/logs/query", json={"q": "level:ERROR | top 5 host", "app": "demo-jenkins"}, headers=hdr)
    assert qres.status_code == 200
    assert qres.json()["kind"] == "table"

    bad = c.post("/api/logs/query", json={"q": "level:ERROR | badpipe"}, headers=hdr)
    assert bad.status_code == 400

    saved = c.post("/api/logs/saved", json={"name": "Demo errors", "query": "level:ERROR", "shared": True}, headers=hdr)
    assert saved.status_code == 200
    sid = saved.json()["id"]
    assert len(c.get("/api/logs/saved", headers=hdr).json()["searches"]) == 1
    assert c.delete(f"/api/logs/saved/{sid}", headers=hdr).status_code == 200

    assert c.get("/api/logs/tail", headers=hdr).status_code == 200
    assert c.get("/api/logs/context", params={"at": datetime.now(timezone.utc).isoformat()}, headers=hdr).status_code == 200
    assert c.get("/api/logs/patterns", headers=hdr).status_code == 200

    r_up = c.post("/api/logs/rules", json={"name": "oom_count", "app": "demo-jenkins", "query": "OutOfMemoryError"}, headers=hdr)
    assert r_up.status_code == 200
    assert len(c.get("/api/logs/rules", headers=hdr).json()["rules"]) == 1
