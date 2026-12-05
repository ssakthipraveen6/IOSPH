from fastapi.testclient import TestClient

from sentinel.main import create_app


def test_livez_and_readyz_and_security_headers(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_DATABASE_URL", f"sqlite:///{tmp_path}/probes.db")
    app = create_app()
    client = TestClient(app)

    live = client.get("/livez")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"
    assert live.headers["x-content-type-options"] == "nosniff"
    assert live.headers["x-frame-options"] == "DENY"

    ready = client.get("/readyz")
    assert ready.status_code in (200, 503)
    assert "db" in ready.json()
