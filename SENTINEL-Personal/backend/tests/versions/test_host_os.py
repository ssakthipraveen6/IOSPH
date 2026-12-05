"""Server OS from the probe SBOM: labels, group drift, targets and end of support."""
from datetime import datetime, timezone
import json

from fastapi.testclient import TestClient

from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.main import create_app
from sentinel.packs.facts import PackFactRow
from sentinel.versions.host_os import os_label, record_host_os, sbom_os

from tests.auth.test_auth_api import FakeDirectory

APP = """schema: 2
app: jenkins
name: Jenkins
owner_group: ops
snow_ci: CI-JNK
target_versions:
  - {category: os, role: database, version: RHEL 9}
components:
  - {id: agents, kind: server, name: Agents, owner_group: ops, role: build_agent, hosts: [a1, a2, a3]}
  - {id: db, kind: server, name: DB, owner_group: ops, role: database, hosts: [db1]}
"""


def test_os_labels():
    assert os_label("Windows Server 2016 Datacenter", "windows", "1607") == ("Windows Server 2016", "windows_server", "2016")
    assert os_label("Windows Server 2012 R2 Standard") == ("Windows Server 2012 R2", "windows_server", "2012")
    assert os_label("Red Hat Enterprise Linux", "rhel", "9.4") == ("RHEL 9", "rhel", "9")
    assert os_label("Ubuntu", "ubuntu", "22.04") == ("Ubuntu 22", "ubuntu", "22")


def test_sbom_os_properties():
    doc = {"metadata": {"component": {"name": "h", "properties": [
        {"name": "sentinel:os_name", "value": "Red Hat Enterprise Linux"}, {"name": "sentinel:os_version", "value": "9.4"}]}}}
    assert sbom_os(doc) == {"name": "Red Hat Enterprise Linux", "id": "", "version": "9.4", "build": ""}
    assert sbom_os({"metadata": {"component": {"name": "h"}}}) is None


def test_versions_api_counts_os_and_flags_drift_and_eol(tmp_path):
    (tmp_path / "apps").mkdir()
    (tmp_path / "apps" / "jenkins.yaml").write_text(APP, encoding="utf-8")
    assert InventoryStore(tmp_path).reload().errors == []
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:",
                        session_secret="test-secret-key-at-least-32-chars-long")
    app = create_app(settings, directory=FakeDirectory())
    inv = app.state.inventory_store.current
    now = datetime.now(timezone.utc)
    with app.state.session_factory() as s:
        for host, name, ver in (("a1", "Windows Server 2022 Datacenter", "21H2"), ("a2", "Windows Server 2022 Datacenter", "21H2"),
                                ("a3", "Windows Server 2012 R2 Standard", ""), ("db1", "Red Hat Enterprise Linux", "8.10")):
            record_host_os(s, host, {"name": name, "id": "rhel" if "Red" in name else "windows", "version": ver, "build": ""}, inv, now)
        s.commit()
        assert json.loads(s.query(PackFactRow).filter_by(key="db1").one().detail_json)["product"] == "rhel"
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})
    body = c.get("/api/versions").json()
    assert body["charts"][0] == {"category": "os", "title": "Operating systems",
                                 "slices": [{"label": "Windows Server 2022", "value": 2},
                                            {"label": "Windows Server 2012 R2", "value": 1}, {"label": "RHEL 8", "value": 1}]}
    by_host = {h["host"]: h for h in body["hosts"]}
    assert by_host["a3"]["drift"] and by_host["a3"]["expected"] == "Windows Server 2022"
    assert by_host["db1"]["drift"] and by_host["db1"]["expected"] == "RHEL 9"
    assert not by_host["a1"]["drift"]
    assert {d["key"]: d["reasons"] for d in body["drift"]} == {"a3": ["group"], "db1": ["target"]}
    assert by_host["a3"]["eol"] == "past"


def test_sbom_upload_records_the_os(tmp_path, monkeypatch):
    (tmp_path / "apps").mkdir()
    (tmp_path / "apps" / "jenkins.yaml").write_text(APP, encoding="utf-8")
    monkeypatch.setenv("SENTINEL_INGEST_TOKEN", "tok")
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:",
                        session_secret="test-secret-key-at-least-32-chars-long", data_dir=tmp_path)
    app = create_app(settings, directory=FakeDirectory())
    sbom = {"bomFormat": "CycloneDX", "components": [], "metadata": {"component": {"name": "a1", "properties": [
        {"name": "sentinel:os_name", "value": "Windows Server 2019 Standard"}]}}}
    r = TestClient(app).post("/api/ingest/sbom", json=sbom, headers={"Authorization": "Bearer tok"})
    assert r.status_code == 200
    with app.state.session_factory() as s:
        row = s.query(PackFactRow).filter_by(kind="host_os", key="a1").one()
        assert (row.app, row.value) == ("jenkins", "Windows Server 2019")
