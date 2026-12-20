"""Final plan F1/F2: cache cleared after writes, dependency map cache, logs tail cursor/filters."""
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from sentinel.api.cache import (
    CacheInvalidationMiddleware,
    cached_view,
    invalidate_view_cache,
    prefixes_for_write,
)
from sentinel.inventory import depmap
from sentinel.stores.logs import LogLine, LogQuery

from tests.api.test_guardrails_c4 import FakeDir


def test_prefixes_for_write_maps_areas():
    assert prefixes_for_write("GET", "/api/inbox/a1/ack") == ()
    got = prefixes_for_write("POST", "/api/inbox/a1/ack")
    assert "/api/inbox" in got and "/api/alerts" in got and "/api/estate" in got
    assert "/api/approvals" in prefixes_for_write("post", "/api/actions/x/run")
    assert "/api/estate" in prefixes_for_write("DELETE", "/api/maintenance")
    assert prefixes_for_write("POST", "/api/unrelated/thing") == ()


def _mini_app() -> tuple[TestClient, dict]:
    state = {"n": 0, "calls": 0}
    app = FastAPI()
    app.add_middleware(CacheInvalidationMiddleware)

    @app.get("/api/inbox")
    @cached_view(600.0)
    def inbox(request: Request) -> dict:
        state["calls"] += 1
        return {"n": state["n"]}

    @app.post("/api/inbox/{aid}/ack")
    def ack(aid: str) -> dict:
        state["n"] += 1
        return {"ok": True}

    @app.post("/api/inbox/{aid}/fail")
    def fail(aid: str) -> dict:
        from fastapi import HTTPException

        state["n"] += 1
        raise HTTPException(status_code=409, detail="no")

    return TestClient(app), state


def test_write_clears_cached_view_so_next_read_is_fresh():
    invalidate_view_cache()
    c, state = _mini_app()
    assert c.get("/api/inbox").json() == {"n": 0}
    assert c.get("/api/inbox").json() == {"n": 0}
    assert state["calls"] == 1  # second read served from cache
    assert c.post("/api/inbox/a1/ack").status_code == 200
    assert c.get("/api/inbox").json() == {"n": 1}
    assert state["calls"] == 2


def test_failed_write_keeps_cache():
    invalidate_view_cache()
    c, state = _mini_app()
    c.get("/api/inbox")
    assert c.post("/api/inbox/a1/fail").status_code == 409
    assert c.get("/api/inbox").json() == {"n": 0}
    assert state["calls"] == 1


def test_cached_dependency_map_reuses_and_rebuilds(monkeypatch):
    built: list = []

    def fake_build(inventory, discovered, now=None, max_age_days=7):
        built.append(1)
        return object()

    monkeypatch.setattr(depmap, "build_dependency_map", fake_build)
    depmap._DEPMAP_CACHE.clear()
    inv_a, inv_b = object(), object()
    t = datetime(2026, 12, 20, 10, 0, 5, tzinfo=timezone.utc)
    m1 = depmap.cached_dependency_map(inv_a, [], now=t)
    m2 = depmap.cached_dependency_map(inv_a, [], now=t + timedelta(seconds=30))
    assert m1 is m2 and len(built) == 1
    depmap.cached_dependency_map(inv_b, [], now=t)  # other inventory (reload)
    assert len(built) == 2
    depmap.cached_dependency_map(inv_a, [], now=t + timedelta(minutes=2))  # next minute
    assert len(built) == 3
    for i in range(20):
        depmap.cached_dependency_map(inv_a, [], now=t + timedelta(minutes=10 + i))
    assert len(depmap._DEPMAP_CACHE) <= depmap._DEPMAP_MAX


class TailStore:
    def __init__(self) -> None:
        self.queries: list[LogQuery] = []

    def search(self, q: LogQuery) -> list[LogLine]:
        self.queries.append(q)
        return []

    def facets(self, q: LogQuery) -> dict:
        return {"app": [], "component": [], "host": [], "level": []}


def _tail_client(tmp_path) -> tuple[TestClient, TailStore]:
    from sentinel.config import Settings
    from sentinel.main import create_app

    store = TailStore()
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=FakeDir(), log_store=store))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    return c, store


def test_tail_passes_filters_and_caps_window(tmp_path):
    c, store = _tail_client(tmp_path)
    old = datetime.now(timezone.utc) - timedelta(hours=3)
    r = c.get(f"/api/logs/tail?after={quote(old.isoformat())}&app=jenkins&component=jenkins-oc1&host=h1&level=error&q=boom")
    assert r.status_code == 200
    q = store.queries[-1]
    assert (q.app, q.component, q.host, q.min_level, q.text) == ("jenkins", "jenkins-oc1", "h1", "error", "boom")
    assert q.end - q.start <= timedelta(minutes=5, seconds=1)


def test_tail_starts_just_after_newest_line(tmp_path):
    c, store = _tail_client(tmp_path)
    newest = datetime.now(timezone.utc) - timedelta(seconds=20)
    assert c.get(f"/api/logs/tail?after={quote(newest.isoformat())}").status_code == 200
    assert store.queries[-1].start == newest + timedelta(milliseconds=1)
