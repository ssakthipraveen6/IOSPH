from pathlib import Path

from fastapi.testclient import TestClient

from sentinel.api.ai_usage import compute_estimated_cost
from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app

ROOT = Path(__file__).parents[3]


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-admins"])


def _client(tmp_path: Path, *, price_per_1k: float | None = None) -> TestClient:
    settings = Settings(
        environment="staging",
        inventory_dir=ROOT / "fixtures/inventory-example",
        database_url=f"sqlite:///{tmp_path / 'ai_usage.db'}",
        ui_dist_dir=tmp_path / "no-ui",
        api_metrics_push=False,
        ai_price_per_1k_tokens=price_per_1k,
    )
    app = create_app(settings=settings, directory=_FakeDir())
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    return c


def test_ai_usage_returns_null_and_price_not_set_by_default(tmp_path: Path):
    c = _client(tmp_path, price_per_1k=None)
    resp = c.get("/api/apps/jenkins/ai-usage")
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["app_id"] == "jenkins"
    assert data["ready"] is False
    assert data["reason"] == "not configured"
    assert data["requests"] is None
    assert data["tokens"] is None
    assert data["latency_ms"] is None
    assert data["error_rate"] is None
    assert data["estimated_cost"] is None
    assert data["estimated_cost_reason"] == "price not set"

    metrics = data["metrics"]
    for key in ("requests", "tokens", "latency_ms", "error_rate"):
        assert metrics[key]["value"] is None
        assert metrics[key]["status"] == "unavailable"
        assert metrics[key]["reason"] == "not configured"
    assert metrics["estimated_cost"]["value"] is None
    assert metrics["estimated_cost"]["reason"] == "price not set"


def test_ai_usage_with_price_configured_but_no_live_tokens(tmp_path: Path):
    c = _client(tmp_path, price_per_1k=0.002)
    resp = c.get("/api/apps/jenkins/ai-usage")
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["price_per_1k_tokens"] == 0.002
    assert data["tokens"] is None
    assert data["estimated_cost"] is None
    assert data["estimated_cost_reason"] == "not configured"
    assert data["metrics"]["estimated_cost"]["reason"] == "not configured"


def test_ai_usage_unknown_app_returns_404(tmp_path: Path):
    c = _client(tmp_path)
    resp = c.get("/api/apps/does-not-exist/ai-usage")
    assert resp.status_code == 404


def test_compute_estimated_cost_helper():
    assert compute_estimated_cost(None, None) == (None, "price not set")
    assert compute_estimated_cost(1500, None) == (None, "price not set")
    assert compute_estimated_cost(None, 0.002) == (None, "not configured")
    assert compute_estimated_cost(2500, 0.002) == (0.005, None)
