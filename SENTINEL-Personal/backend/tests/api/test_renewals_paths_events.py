from pathlib import Path

from fastapi.testclient import TestClient

from sentinel.config import Settings
from sentinel.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        environment="staging",
        directory="fake",
        secret_provider="env",
        database_url=f"sqlite:///{tmp_path / 'renewals_paths.db'}",
        inventory_dir=Path("../fixtures/inventory-example"),
    )
    return TestClient(create_app(settings=settings))


def test_network_paths_renewals_and_platform_slos(tmp_path: Path):
    with _make_client(tmp_path) as client:
        login = client.post("/api/auth/login", json={"username": "admin", "password": "pw"})
        assert login.status_code == 200
        csrf = client.cookies.get("sentinel_csrf", "")
        headers = {"X-CSRF-Token": csrf} if csrf else {}

        # Network paths endpoint
        apps = client.get("/api/apps").json()["apps"]
        first_app = apps[0]["app"]
        np = client.get(f"/api/apps/{first_app}/network-paths")
        assert np.status_code == 200
        assert np.json()["app"] == first_app
        assert isinstance(np.json()["paths"], list)

        # Renewals CRUD
        put_r = client.put(
            "/api/renewals/cert:jenkins.corp.local",
            json={"state": "requested", "ticket": "CHG-12345", "owner": "devops"},
            headers=headers,
        )
        assert put_r.status_code == 200
        assert put_r.json()["state"] == "requested"
        assert put_r.json()["ticket"] == "CHG-12345"

        list_r = client.get("/api/renewals")
        assert list_r.status_code == 200
        assert any(r["asset_id"] == "cert:jenkins.corp.local" and r["state"] == "requested" for r in list_r.json()["renewals"])

        # Platform self-SLOs endpoint
        slos = client.get("/api/platform/slos")
        assert slos.status_code == 200
        assert len(slos.json()["slos"]) >= 4

        # Signed webhook rejects invalid signature
        bad_wh = client.post(
            "/api/ingest/events",
            content=b'{"event":"deploy"}',
            headers={"X-Sentinel-Timestamp": "1000", "X-Sentinel-Signature": "bad"},
        )
        assert bad_wh.status_code == 401
