from fastapi.testclient import TestClient

from sentinel.config import Settings
from sentinel.main import create_app


def _make_app(tmp_path):
    ui_dist = tmp_path / "dist"
    assets = ui_dist / "assets"
    assets.mkdir(parents=True)
    (ui_dist / "index.html").write_text("<html><body>hello</body></html>", encoding="utf-8")
    (assets / "app-abc123.js").write_text("console.log('hi');", encoding="utf-8")
    big_payload = "x" * 2048
    (assets / "big-abc123.js").write_text(big_payload, encoding="utf-8")

    settings = Settings(
        environment="staging",
        directory="fake",
        secret_provider="env",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        ui_dist_dir=ui_dist,
        api_metrics_push=False,
    )
    app = create_app(settings=settings)

    @app.get("/api/test-big")
    def test_big():
        return {"data": "a" * 3000}

    return app


def test_middleware_headers_timing_and_gzip(tmp_path):
    app = _make_app(tmp_path)
    client = TestClient(app)

    # Small API response: Server-Timing, Cache-Control: no-store, security headers, no gzip.
    r_small = client.get("/api/ping", headers={"Accept-Encoding": "gzip"})
    assert r_small.status_code == 200
    assert "server-timing" in r_small.headers
    assert "total;dur=" in r_small.headers["server-timing"]
    assert r_small.headers.get("cache-control") == "no-store"
    assert r_small.headers.get("x-content-type-options") == "nosniff"
    assert r_small.headers.get("x-frame-options") == "DENY"
    assert r_small.headers.get("content-encoding") is None

    # Large response (>= 1024 bytes): gzipped.
    r_big = client.get("/assets/big-abc123.js", headers={"Accept-Encoding": "gzip"})
    assert r_big.status_code == 200
    assert r_big.headers.get("content-encoding") == "gzip"
    assert "server-timing" in r_big.headers

    # Immutable assets cache header.
    r_asset = client.get("/assets/app-abc123.js")
    assert r_asset.status_code == 200
    assert r_asset.headers.get("cache-control") == "public, max-age=31536000, immutable"

    # SPA fallback index.html gets no-cache.
    r_spa = client.get("/some/ui/route")
    assert r_spa.status_code == 200
    assert r_spa.headers.get("cache-control") == "no-cache"
