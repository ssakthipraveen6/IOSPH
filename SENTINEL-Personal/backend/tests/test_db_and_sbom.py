"""Tests for Plan 9 Task 7: Oracle/SQL Server gateway config, DB lag/backup API, and SBOM ingest."""
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.collect.gateway_config import render_gateway_config
from sentinel.config import Settings
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component
from sentinel.main import create_app
from sentinel.stores.metrics import Sample


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_gateway_config_renders_postgresql_oracle_and_sqlserver():
    app = AppFile(
        app="erp",
        name="ERP",
        owner_group="dba",
        snow_ci="CI-ERP",
        components=[
            Component(id="pg", kind="database", name="PG", owner_group="dba", hosts=["pg.local"], engine="postgresql"),
            Component(id="ora", kind="database", name="Oracle", owner_group="dba", hosts=["ora.local"], engine="oracle", service_name="ORCL"),
            Component(id="mssql", kind="database", name="MSSQL", owner_group="dba", hosts=["sql.local"], engine="sqlserver", instance="PROD"),
        ],
    )
    inv = Inventory(
        apps={"erp": app},
        components={f"erp/{c.id}": c for c in app.components},
    )
    cfg = render_gateway_config(inv, Settings())
    assert "postgresql/erp-pg:" in cfg
    assert "pg.local:5432" in cfg
    assert "oracledb/erp-ora:" in cfg
    assert "ora.local:1521" in cfg
    assert "sqlserver/erp-mssql:" in cfg
    assert "sql.local:1433" in cfg


def test_databases_api_shows_engine_lag_and_not_configured(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir()
    (apps_dir / "erp.yaml").write_text(
        """
schema: 2
app: erp
name: ERP
owner_group: dba
snow_ci: CI-ERP
components:
  - id: ora
    kind: database
    name: Oracle
    owner_group: dba
    engine: oracle
    hosts: ["ora.local"]
""",
        encoding="utf-8",
    )

    class _FakeMetrics:
        def instant(self, q: str):
            now = datetime.now(timezone.utc)
            if "db_backup_age_hours" in q:
                return [Sample(labels={"sentinel_component": "erp/ora"}, value=6.5, at=now, name="db_backup_age_hours")]
            return []

    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=_FakeDir(), metrics=_FakeMetrics()))
    c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})

    r = c.get("/api/databases").json()
    row = r["databases"][0]
    assert row["engine"] == "oracle"
    assert row["backup_age_h"] == 6.5
    assert row["replication_lag_s"] == "not_configured"


def test_sbom_ingest_rejects_bad_token_oversize_and_writes_valid_sbom(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_INGEST_TOKEN", "valid-ingest-token")
    settings = Settings(
        environment="staging",
        inventory_dir=tmp_path,
        database_url="sqlite:///:memory:",
        ingest_tokens=["SENTINEL_INGEST_TOKEN"],
        data_dir=tmp_path / "data",
    )
    c = TestClient(create_app(settings, directory=_FakeDir()))

    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "metadata": {"component": {"name": "srv-01"}},
        "components": [{"type": "library", "name": "openssl", "version": "3.0.13"}],
    }

    # Wrong token -> 401/403
    r_bad = c.post("/api/ingest/sbom", json=sbom, headers={"Authorization": "Bearer wrong"})
    assert r_bad.status_code in (401, 403)

    # Valid token -> 200 & writes file
    r_ok = c.post("/api/ingest/sbom", json=sbom, headers={"Authorization": "Bearer valid-ingest-token"})
    assert r_ok.status_code == 200
    assert (tmp_path / "data" / "sbom" / "srv-01.json").is_file()

    # Oversize > 10 MB -> 413
    big = b"x" * (10 * 1024 * 1024 + 10)
    r_big = c.post(
        "/api/ingest/sbom",
        content=big,
        headers={"Authorization": "Bearer valid-ingest-token", "Content-Type": "application/json"},
    )
    assert r_big.status_code == 413


def test_fleet_state_endpoint_needs_ingest_token(monkeypatch, tmp_path):
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient

    from sentinel.config import Settings
    from sentinel.main import create_app
    from sentinel.stores.metrics import Sample

    monkeypatch.setenv("SENTINEL_INGEST_TOKEN", "good-token")
    app = create_app(Settings(environment="staging", database_url=f"sqlite:///{tmp_path}/t.db", inventory_dir=tmp_path))
    now = datetime.now(timezone.utc)

    class FakeMetrics:
        def instant(self, q):
            if 'host_name="jnk-ctl-01"' in q:
                return [Sample(labels={"host_name": "jnk-ctl-01"}, value=now.timestamp(), at=now)]
            return []

    with TestClient(app) as client:
        app.state.metrics = FakeMetrics()
        assert client.get("/api/ingest/fleet-state/jnk-ctl-01").status_code == 401
        assert client.get("/api/ingest/fleet-state/jnk-ctl-01", headers={"Authorization": "Bearer nope"}).status_code == 403
        ok = client.get("/api/ingest/fleet-state/jnk-ctl-01", headers={"Authorization": "Bearer good-token"})
        assert ok.json()["state"] == "reporting"
        none = client.get("/api/ingest/fleet-state/other", headers={"Authorization": "Bearer good-token"})
        assert none.json()["state"] == "never_reported"
