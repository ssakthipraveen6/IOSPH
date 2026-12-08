from datetime import datetime, timezone
from pathlib import Path
from fastapi.testclient import TestClient

from sentinel.auth.ldap import Directory, DirectoryUser
from sentinel.config import Settings
from sentinel.correlate.engine import ProblemRow
from sentinel.main import create_app
from sentinel.stores.metrics import Sample, Series


class _FakeDir(Directory):
    def authenticate(self, username: str, password: str) -> DirectoryUser | None:
        return DirectoryUser(
            username=username,
            display_name=username,
            email=f"{username}@example.com",
            groups=["sentinel-viewers"],
        )


def _client(tmp_path: Path, metrics=None) -> tuple[TestClient, object]:
    root = Path(__file__).resolve().parents[3]
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'sc.db'}",
            inventory_dir=str(root / "fixtures/inventory-example"),
            demo_env=True,
            demo_inventory_dir=str(root / "fixtures/inventory-demo"),
            environment="staging",
            environments=["prod", "staging"],
            session_secret="test-secret-key-at-least-32-bytes-long",
        ),
        directory=_FakeDir(),
        metrics=metrics,
    )
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": "alice", "password": "pw"})
    assert r.status_code == 200
    return c, app


def test_scorecard_returns_products(tmp_path: Path) -> None:
    c, _ = _client(tmp_path)
    r = c.get("/api/scorecard")
    assert r.status_code == 200
    body = r.json()
    assert "products" in body
    assert isinstance(body["products"], list)
    if body["products"]:
        row = body["products"][0]
        assert {
            "app",
            "name",
            "availability_pct",
            "p95_journey_ms",
            "change_points",
            "open_cves",
            "dominant_cause_layer",
        } <= set(row)


def test_scorecard_demo_env_has_data(tmp_path: Path) -> None:
    c, _ = _client(tmp_path)
    r = c.get("/api/scorecard", headers={"X-Sentinel-Env": "stg_demo"})
    assert r.status_code == 200
    body = r.json()
    assert len(body["products"]) > 0


def test_scorecard_strips_app_prefix_and_scopes_metrics(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc)
    seen_filters: list[object] = []

    class _ScopedMetrics:
        def instant_by_name(self, names, extra_filters=None):
            seen_filters.append(extra_filters)
            return {
                "url_response_ms": [
                    Sample(name="url_response_ms", labels={"sentinel_app": "demo-bitbucket"}, value=120.0, at=now),
                    # Out-of-scope app sample should be ignored if returned
                    Sample(name="url_response_ms", labels={"sentinel_app": "prod-only-app"}, value=999.0, at=now),
                ]
            }

        def range(self, query, start, end, step=300, extra_filters=None):
            return [Series(labels={"sentinel_app": "demo-bitbucket"}, points=[(now, 100.0)])]

        def instant(self, query):
            return []

    c, app = _client(tmp_path, metrics=_ScopedMetrics())
    with app.state.session_factory() as s:
        s.add(
            ProblemRow(
                id="p-bb-1",
                status="open",
                root="change:123",
                layer="change",
                confidence=0.9,
                affected_apps=["app:demo-bitbucket"],
                started_at=now,
            )
        )
        s.commit()

    r = c.get("/api/scorecard", headers={"X-Sentinel-Env": "stg_demo"})
    assert r.status_code == 200
    assert len(seen_filters) > 0 and seen_filters[0] is not None
    by_app = {row["app"]: row for row in r.json()["products"]}
    assert by_app["demo-bitbucket"]["dominant_cause_layer"] == "change"
    assert by_app["demo-bitbucket"]["p95_journey_ms"] == 120.0
    assert by_app["demo-bitbucket"]["p95_prev_ms"] == 100.0
