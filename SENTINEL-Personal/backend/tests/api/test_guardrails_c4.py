"""Final plan C4: query window, unfiltered long log scan, rate limit, error body."""
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, quote

from fastapi.testclient import TestClient
import httpx

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.ratelimit import RateLimiter, endpoint_group
from sentinel.stores.logs import LogLine, LogQuery
from sentinel.stores.metrics import MetricsClient


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


class FakeLogStore:
    def __init__(self) -> None:
        self.queries: list[LogQuery] = []

    def search(self, q: LogQuery) -> list[LogLine]:
        self.queries.append(q)
        return []

    def facets(self, q: LogQuery) -> dict:
        self.queries.append(q)
        return {"app": [], "component": [], "host": [], "level": []}


def _iso(dt: datetime) -> str:
    return quote(dt.isoformat())


def _client(tmp_path, **kw) -> tuple[TestClient, list]:
    seen: list = []

    def handler(req: httpx.Request) -> httpx.Response:
        params = dict(req.url.params)
        if req.content:
            params.update({k: v[0] for k, v in parse_qs(req.content.decode()).items()})
        seen.append(params)
        return httpx.Response(200, json={"status": "success", "data": {"result": []}})

    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)))
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:", **kw)
    c = TestClient(create_app(settings, directory=FakeDir(), metrics=metrics, log_store=FakeLogStore()))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    c.headers["X-CSRF-Token"] = c.cookies.get("sentinel_csrf") or ""
    return c, seen


def test_metrics_range_over_limit_is_422_with_error_body(tmp_path):
    c, _ = _client(tmp_path)
    now = datetime.now(timezone.utc)
    r = c.get(f"/api/metrics/query?q=up&from={_iso(now - timedelta(days=120))}&to={_iso(now)}")
    assert r.status_code == 422
    body = r.json()
    assert body["error"] == "invalid_request"
    assert "90 days" in body["detail"]
    assert body["request_id"] and r.headers["x-request-id"] == body["request_id"]


def test_metrics_step_grows_so_points_stay_under_limit(tmp_path):
    c, seen = _client(tmp_path)
    now = datetime.now(timezone.utc)
    r = c.get(f"/api/metrics/query?q=up&from={_iso(now - timedelta(days=30))}&to={_iso(now)}")
    assert r.status_code == 200
    step = float(str([p for p in seen if "step" in p][-1]["step"]).rstrip("s"))
    assert (30 * 86400) / step <= 11_000
    # A 1 h range keeps the 60 s scrape step.
    c.get(f"/api/metrics/query?q=up&from={_iso(now - timedelta(hours=1))}&to={_iso(now)}")
    assert float(str([p for p in seen if "step" in p][-1]["step"]).rstrip("s")) == 60


def test_metrics_bad_time_is_422_not_500(tmp_path):
    c, _ = _client(tmp_path)
    r = c.get("/api/metrics/query?q=up&from=yesterday")
    assert r.status_code == 422
    assert r.json()["error"] == "invalid_request"


def test_unfiltered_log_scan_over_24h_refused(tmp_path):
    c, _ = _client(tmp_path)
    now = datetime.now(timezone.utc)
    frm = _iso(now - timedelta(days=3))
    r = c.get(f"/api/logs?from={frm}&q=timeout")
    assert r.status_code == 422
    assert "24 hours" in r.json()["detail"]
    assert c.get(f"/api/logs/facets?from={frm}").status_code == 422
    # Any one of app, component, host or level is enough.
    assert c.get(f"/api/logs?from={frm}&app=jenkins").status_code == 200
    assert c.get(f"/api/logs?from={frm}&level=ERROR").status_code == 200
    # Up to 24 h needs no filter.
    assert c.get(f"/api/logs?from={_iso(now - timedelta(hours=23))}").status_code == 200
    # End before start.
    assert c.get(f"/api/logs?from={_iso(now)}&to={_iso(now - timedelta(hours=1))}").status_code == 422


def test_log_query_language_scope_counts_as_filter(tmp_path):
    c, _ = _client(tmp_path)
    now = datetime.now(timezone.utc)
    frm = (now - timedelta(days=3)).isoformat()
    r = c.post("/api/logs/query", json={"q": "timeout", "from_ts": frm})
    assert r.status_code == 422
    r = c.post("/api/logs/query", json={"q": "level:ERROR timeout", "from_ts": frm})
    assert r.status_code == 200


def test_not_found_has_standard_error_body(tmp_path):
    c, _ = _client(tmp_path)
    r = c.get("/api/apps/does-not-exist")
    assert r.status_code == 404
    body = r.json()
    assert set(body) == {"error", "detail", "request_id"}
    assert body["error"] == "not_found"


def test_validation_error_keeps_fastapi_detail_list(tmp_path):
    c, _ = _client(tmp_path)
    r = c.post("/api/logs/query", json={"q": 5})
    assert r.status_code == 422
    body = r.json()
    assert isinstance(body["detail"], list) and body["error"] == "invalid_request"


def test_rate_limit_429_with_retry_after(tmp_path):
    c, _ = _client(tmp_path, api_rate_heavy_per_s=1)
    codes = [c.get("/api/logs").status_code for _ in range(8)]
    assert codes[:5] == [200] * 5  # 5 s burst
    assert 429 in codes
    r = c.get("/api/logs")
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1
    body = r.json()
    assert body["error"] == "rate_limited" and body["request_id"]
    # Interactive calls use their own bucket and still work.
    assert c.get("/api/auth/me").status_code == 200
    assert c.get("/api/apps").status_code == 200


def test_rate_limit_can_be_switched_off(tmp_path):
    c, _ = _client(tmp_path, api_rate_heavy_per_s=1, api_rate_limit_enabled=False)
    assert all(c.get("/api/logs").status_code == 200 for _ in range(12))


def test_endpoint_groups_and_worker_split():
    assert endpoint_group("/api/logs") == "heavy"
    assert endpoint_group("/api/logs/facets") == "heavy"
    assert endpoint_group("/api/logs/tail") == "interactive"
    assert endpoint_group("/api/apps") == "interactive"
    assert endpoint_group("/api/health") is None
    assert endpoint_group("/api/ingest/events") is None
    assert endpoint_group("/api/auth/login") is None
    assert endpoint_group("/assets/x.js") is None
    lim = RateLimiter(20, 2, workers=2)
    assert lim.rates == {"interactive": 10.0, "heavy": 1.0}
    # Burst of 5 s at 1/s, then refused, then refilled after 1 s.
    assert all(lim.allow("u", "heavy", now=100.0) for _ in range(5))
    assert not lim.allow("u", "heavy", now=100.0)
    assert lim.allow("u", "heavy", now=101.0)
    # Another user has their own bucket.
    assert lim.allow("other", "heavy", now=100.0)
