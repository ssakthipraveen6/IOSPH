from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from sentinel.main import create_app

PUBLIC_API_PREFIXES = ("/api/auth/", "/api/health", "/api/ping", "/api/chatops/callback")


def test_all_non_public_api_routes_reject_unauthenticated_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("SENTINEL_DATABASE_URL", f"sqlite:///{tmp_path}/auth.db")
    app = create_app()
    client = TestClient(app)

    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        if not route.path.startswith("/api/"):
            continue
        if route.path == "/api/health" or any(route.path.startswith(p) for p in PUBLIC_API_PREFIXES):
            continue
        for method in route.methods:
            if method in ("HEAD", "OPTIONS"):
                continue
            path = route.path.replace("{app_id}", "jenkins").replace("{id}", "1").replace("{kind}", "app")
            resp = client.request(method, path)
            assert resp.status_code in (401, 403), f"{method} {route.path} returned {resp.status_code} without auth"
