"""Final plan F3: a facet that timed out is left out and the answer says degraded."""
from fastapi.testclient import TestClient

from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.stores.logs import LogQuery

from tests.api.test_guardrails_c4 import FakeDir


class PartialStore:
    def search(self, q: LogQuery) -> list:
        return []

    def facets(self, q: LogQuery, top: int = 10) -> dict:
        return {"app": [("jenkins", 4)], "component": [], "level": [("ERROR", 1)]}


class FullStore(PartialStore):
    def facets(self, q: LogQuery, top: int = 10) -> dict:
        return {"app": [], "component": [], "host": [("h1", 2)], "level": []}


def _client(tmp_path, store) -> TestClient:
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=FakeDir(), log_store=store))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    return c


def test_missing_facet_is_empty_and_degraded(tmp_path):
    body = _client(tmp_path, PartialStore()).get("/api/logs/facets").json()
    assert body["app"] == [["jenkins", 4]] and body["host"] == [] and body["degraded"] is True


def test_full_facets_not_degraded(tmp_path):
    body = _client(tmp_path, FullStore()).get("/api/logs/facets").json()
    assert body["host"] == [["h1", 2]] and "degraded" not in body
