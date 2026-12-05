from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.correlate.engine import ProblemRow
from sentinel.envscope import Scope, series_filter
from sentinel.inventory.loader import InventoryStore
from sentinel.inventory.models import AppFile
from sentinel.main import create_app


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_problems_paging_and_open_first(tmp_path):
    settings = Settings(
        environment="staging",
        inventory_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'prob.db'}",
        api_metrics_push=False,
    )
    app = create_app(settings=settings, directory=_FakeDir())
    now = datetime.now(timezone.utc)
    with app.state.session_factory() as s:
        s.add(ProblemRow(id="p-closed-new", status="closed", root="x", layer="app", confidence=0.8, started_at=now - timedelta(minutes=1)))
        s.add(ProblemRow(id="p-open-old", status="open", root="x", layer="app", confidence=0.8, started_at=now - timedelta(hours=2)))
        s.add(ProblemRow(id="p-closed-old", status="closed", root="x", layer="app", confidence=0.8, started_at=now - timedelta(hours=5)))
        s.commit()

    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})

    r1 = c.get("/api/problems?limit=2&cursor=0").json()
    assert [p["id"] for p in r1["problems"]] == ["p-open-old", "p-closed-new"]
    assert r1["next_cursor"] == 2

    r2 = c.get("/api/problems?limit=2&cursor=2").json()
    assert [p["id"] for p in r2["problems"]] == ["p-closed-old"]
    assert r2["next_cursor"] is None


def test_inventory_touch_and_scope_cache(tmp_path):
    store = InventoryStore(tmp_path)
    store.reload()
    inv = store.current
    s1 = Scope.of(inv)
    s2 = Scope.of(inv)
    assert s1 is s2
    f1 = series_filter(s1)
    f2 = series_filter(s1)
    assert f1 == f2 and f1 is not f2

    v0 = store._version
    inv.apps["extra"] = AppFile(app="extra", name="Extra", owner_group="ops", snow_ci="CI-X")
    store.touch()
    assert store._version == v0 + 1
