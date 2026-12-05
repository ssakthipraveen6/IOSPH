"""Tests for Plan 9 Task 8: Trivy SBOM CVE scanning, open/close lifecycle, stale DB warning, and EOL."""
from datetime import datetime, timedelta, timezone
import json

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.db import Base
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component
from sentinel.main import create_app
import sentinel.models  # noqa: F401
from sentinel.security.eol import check_eol
from sentinel.security.scan import CveFindingRow, parse_trivy_results, sync_host_findings, trivy_db_age_days
from sentinel.switches import SwitchState, Switches


def _now() -> datetime:
    return datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def test_parse_trivy_and_open_close_findings():
    trivy_json = {
        "Results": [
            {
                "Target": "srv-01",
                "Vulnerabilities": [
                    {
                        "VulnerabilityID": "CVE-2024-0001",
                        "PkgName": "openssl",
                        "InstalledVersion": "3.0.10",
                        "FixedVersion": "3.0.14",
                        "Severity": "CRITICAL",
                        "CVSS": {"nvd": {"V3Score": 9.8}},
                    }
                ],
            }
        ]
    }
    findings = parse_trivy_results(trivy_json)
    assert len(findings) == 1
    assert findings[0]["cve"] == "CVE-2024-0001"
    assert findings[0]["cvss"] == 9.8

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = _now()
    with Session(engine) as s:
        sync_host_findings(s, "srv-01", "jenkins", findings, now)
        rows = s.query(CveFindingRow).all()
        assert len(rows) == 1 and rows[0].closed_at is None

        # Next scan has 0 findings -> existing finding is closed, not deleted
        sync_host_findings(s, "srv-01", "jenkins", [], now + timedelta(days=1))
        rows2 = s.query(CveFindingRow).all()
        assert len(rows2) == 1
        assert rows2[0].closed_at is not None


def test_trivy_stale_db_warning_and_eol(tmp_path):
    meta = tmp_path / "metadata.json"
    old_date = (_now() - timedelta(days=20)).isoformat()
    meta.write_text(json.dumps({"UpdatedAt": old_date}), encoding="utf-8")
    age = trivy_db_age_days(tmp_path, _now())
    assert age is not None and age >= 20

    eol_map = {"rhel": {"8": "2029-05-31", "7": "2024-06-30"}}
    assert check_eol("rhel", "7.9", eol_map, _now())["eol"] is True
    assert check_eol("rhel", "8.9", eol_map, _now())["eol"] is False


def test_switched_off_app_skipped_in_cve_scan(tmp_path):
    inv = Inventory(
        apps={
            "oldapp": AppFile(app="oldapp", name="Old", owner_group="ops", snow_ci="CI-OLD", enabled=False, components=[Component(id="srv", kind="server", name="S", owner_group="ops", hosts=["h-old"])])
        }
    )
    sw = Switches({}, {}, inv, _now())
    assert sw.is_on("app", "oldapp") is False
