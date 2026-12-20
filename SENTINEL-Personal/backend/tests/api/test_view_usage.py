"""Tests for per-user view usage tracking (POST /api/audit/view, GET /api/audit/usage)."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from sentinel.api.audit import _reset_usage_throttle
from sentinel.config import Settings
from sentinel.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        environment="staging",
        directory="fake",
        secret_provider="env",
        database_url=f"sqlite:///{tmp_path / 'usage.db'}",
        inventory_dir=Path("../fixtures/inventory-example"),
    )
    return TestClient(create_app(settings=settings))


def test_view_usage_records_throttles_and_aggregates(tmp_path: Path):
    _reset_usage_throttle()
    with _make_client(tmp_path) as client:
        # Sign in as viewer first: can record own view open, cannot read /usage
        r_v = client.post("/api/auth/login", json={"username": "user", "password": "pw"})
        assert r_v.status_code == 200
        csrf_v = client.cookies.get("sentinel_csrf", "")
        hv = {"X-CSRF-Token": csrf_v} if csrf_v else {}

        p1 = client.post("/api/audit/view", json={"view_id": "home", "env": "staging"}, headers=hv)
        assert p1.status_code == 200
        assert p1.json() == {"recorded": True, "throttled": False}

        # Immediate repeat for same (user, view) is throttled
        p2 = client.post("/api/audit/view", json={"view_id": "home", "env": "staging"}, headers=hv)
        assert p2.status_code == 200
        assert p2.json() == {"recorded": False, "throttled": True}

        # Different view records immediately
        p3 = client.post("/api/audit/view", json={"view_id": "apps", "env": "staging"}, headers=hv)
        assert p3.status_code == 200
        assert p3.json() == {"recorded": True, "throttled": False}

        # Viewer forbidden from /api/audit/usage
        assert client.get("/api/audit/usage").status_code == 403

        # Sign in as admin and inspect aggregated usage
        client.post("/api/auth/logout", headers=hv)
        r_a = client.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        assert r_a.status_code == 200
        csrf_a = client.cookies.get("sentinel_csrf", "")
        ha = {"X-CSRF-Token": csrf_a} if csrf_a else {}

        client.post("/api/audit/view", json={"view_id": "home", "env": "staging"}, headers=ha)

        usage = client.get("/api/audit/usage?days=30")
        assert usage.status_code == 200
        data = usage.json()
        assert data["active_users"] == 2
        assert data["total_opens"] == 3
        by_view = {v["view_id"]: v for v in data["by_view"]}
        assert by_view["home"]["opens"] == 2
        assert by_view["home"]["unique_users"] == 2
        assert by_view["apps"]["opens"] == 1
        assert by_view["apps"]["unique_users"] == 1
