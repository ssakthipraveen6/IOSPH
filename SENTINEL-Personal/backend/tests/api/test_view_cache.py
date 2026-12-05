from concurrent.futures import ThreadPoolExecutor
import threading
import time

from fastapi import Request
from fastapi.testclient import TestClient

from sentinel.api.cache import cached_view, invalidate_view_cache
from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-admins"])


def test_view_cache_env_expiry_singleflight_and_degraded(tmp_path):
    invalidate_view_cache()
    now = [100.0]
    calls = {"count": 0, "degraded": False}
    lock = threading.Lock()

    settings = Settings(
        environment="staging",
        environments=["prod", "staging"],
        inventory_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'cache.db'}",
        ui_dist_dir=tmp_path / "no-ui",
        api_metrics_push=False,
    )
    app = create_app(settings=settings, directory=_FakeDir())

    @app.get("/api/test-cached")
    @cached_view(15.0, clock=lambda: now[0])
    def _cached_ep(request: Request):
        with lock:
            calls["count"] += 1
        time.sleep(0.05)
        return {"env_hit": calls["count"], "degraded": calls["degraded"]}

    # Place test route before spa_fallback if any, though ui_dist_dir doesn't exist here.
    c = TestClient(app)

    # PROD and STG never share an entry.
    r_prod = c.get("/api/test-cached", headers={"X-Sentinel-Env": "prod"})
    r_stg = c.get("/api/test-cached", headers={"X-Sentinel-Env": "staging"})
    assert r_prod.json()["env_hit"] != r_stg.json()["env_hit"]
    assert calls["count"] == 2

    # Cache hit within TTL.
    r_prod2 = c.get("/api/test-cached", headers={"X-Sentinel-Env": "prod"})
    assert r_prod2.json() == r_prod.json()
    assert calls["count"] == 2

    # Expiry after TTL.
    now[0] = 116.0
    r_prod3 = c.get("/api/test-cached", headers={"X-Sentinel-Env": "prod"})
    assert r_prod3.json()["env_hit"] == 3

    # Single computation under 10 concurrent requests.
    now[0] = 200.0
    before = calls["count"]
    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(c.get, "/api/test-cached", headers={"X-Sentinel-Env": "prod"}) for _ in range(10)]
        results = [f.result().json()["env_hit"] for f in futs]
    assert calls["count"] == before + 1
    assert len(set(results)) == 1

    # Degraded result is not stored.
    now[0] = 300.0
    calls["degraded"] = True
    c.get("/api/test-cached", headers={"X-Sentinel-Env": "prod"})
    calls["degraded"] = False
    before2 = calls["count"]
    c.get("/api/test-cached", headers={"X-Sentinel-Env": "prod"})
    assert calls["count"] == before2 + 1

    # Cleared on inventory reload and switch save.
    c.get("/api/test-cached", headers={"X-Sentinel-Env": "prod"})
    before3 = calls["count"]
    app.state.inventory_store.reload()
    c.get("/api/test-cached", headers={"X-Sentinel-Env": "prod"})
    assert calls["count"] == before3 + 1

    # Cleared on switch save.
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    csrf = c.cookies.get("sentinel_csrf", "")
    r_sw = c.put(
        "/api/switches/view/capacity",
        json={"on": True, "reason": "test"},
        headers={"X-CSRF-Token": csrf},
    )
    assert r_sw.status_code in (200, 204)
    before4 = calls["count"]
    c.get("/api/test-cached", headers={"X-Sentinel-Env": "prod"})
    assert calls["count"] == before4 + 1
