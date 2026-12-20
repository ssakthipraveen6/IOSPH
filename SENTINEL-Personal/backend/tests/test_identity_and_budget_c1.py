"""Final plan C1: log arrival time, redaction flag, gateway identity on logs, series budget per app."""
from datetime import datetime, timedelta, timezone
import os

from fastapi.testclient import TestClient
import httpx
import yaml

from sentinel.auth.ldap import DirectoryUser
from sentinel.collect.gateway_config import render_gateway_config
from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.inventory.loader import Inventory, InventoryStore
from sentinel.main import create_app
from sentinel.stores.logs import LogLine, LogQuery, arrival_delay_s, is_redacted, observed_at
from sentinel.stores.metrics import Sample
from sentinel.worker import JobContext

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)


def _line(at: datetime, attrs: dict) -> LogLine:
    return LogLine(at, "jenkins", "jenkins/ctl", "h1", "ERROR", "boom", attrs)


def test_observed_time_and_delay():
    seen = NOW + timedelta(minutes=12)
    ln = _line(NOW, {"sentinel.observed_time": str(int(seen.timestamp() * 1e9))})
    assert observed_at(ln) == seen.replace(microsecond=0) or abs((observed_at(ln) - seen).total_seconds()) < 1e-3
    assert arrival_delay_s(ln) == 720
    # Not recorded (older gateway config) -> no delay shown.
    assert arrival_delay_s(_line(NOW, {})) is None
    # Agent clock ahead of the gateway: never a negative delay.
    early = _line(NOW, {"sentinel.observed_time": str(int((NOW - timedelta(seconds=30)).timestamp() * 1e9))})
    assert arrival_delay_s(early) == 0
    assert observed_at(_line(NOW, {"sentinel.observed_time": "garbage"})) is None


def test_redacted_flag():
    assert is_redacted(_line(NOW, {"sentinel.redacted": "true"}))
    assert not is_redacted(_line(NOW, {}))


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


class Store:
    def __init__(self, lines):
        self.lines = lines

    def search(self, q: LogQuery):
        return self.lines


def test_log_api_returns_late_and_redacted(tmp_path):
    at = datetime.now(timezone.utc) - timedelta(minutes=30)
    late = _line(at, {"sentinel.observed_time": str(int((at + timedelta(minutes=10)).timestamp() * 1e9)), "sentinel.redacted": "true"})
    ontime = _line(at, {"sentinel.observed_time": str(int((at + timedelta(seconds=5)).timestamp() * 1e9))})
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=FakeDir(), log_store=Store([late, ontime])))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    lines = c.get("/api/logs").json()["lines"]
    assert lines[0]["late"] is True and lines[0]["delay_s"] == 600 and lines[0]["redacted"] is True
    assert lines[0]["observed_at"].endswith("Z")
    assert lines[1]["late"] is False and lines[1]["redacted"] is False
    tail = c.get("/api/logs/tail").json()["lines"]
    assert tail and "delay_s" in tail[0]


def test_gateway_sets_observed_time_and_identity_on_logs_only():
    doc = yaml.safe_load(render_gateway_config(Inventory(), Settings(site="site2")))
    procs = doc["processors"]
    stmts = procs["transform/observed"]["log_statements"][0]["statements"]
    assert any("sentinel.observed_time" in s and "observed_time_unix_nano" in s for s in stmts)
    redact = procs["transform/redact"]["log_statements"][0]["statements"]
    assert any('"sentinel.redacted"' in s for s in redact)
    ident = {a["key"]: a for a in procs["resource/identity"]["attributes"]}
    assert ident["site"]["value"] == "site2" and ident["site"]["action"] == "insert"
    pipes = doc["service"]["pipelines"]
    assert "transform/observed" in pipes["logs"]["processors"]
    assert "resource/identity" in pipes["logs"]["processors"]
    # A gateway label on metrics would split series when an agent fails over.
    for name, pipe in pipes.items():
        if name.startswith("metrics"):
            assert "resource/identity" not in pipe["processors"], name


def test_series_budget_counts_every_app_with_focus_label(monkeypatch):
    import sentinel.jobs.registry as reg

    seen: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(dict(req.url.params))
        return httpx.Response(200, json={"status": "success", "data": {
            "seriesCountByFocusLabelValue": [{"name": "jenkins", "value": 25000}, {"name": "nexusiq", "value": 900}],
            "seriesCountByLabelValuePair": [],
        }})

    written: list[Sample] = []

    class W(MetricWriter):
        def __init__(self):
            super().__init__([])

        def write(self, samples):
            written.extend(samples)

    ctx = JobContext(settings=Settings(victoria_url="http://vm", series_budget_per_app=20_000),
                     inventory_store=InventoryStore(os.devnull), writer=W())
    monkeypatch.setattr(JobContext, "make_http", lambda self: httpx.Client(transport=httpx.MockTransport(handler)))
    reg._series_budget(ctx)
    assert seen["focusLabel"] == "sentinel_app" and int(seen["topN"]) >= 1000
    over = {s.labels["sentinel_app"]: s.value for s in written if s.name == "sentinel_series_over_budget"}
    assert over == {"jenkins": 1.0, "nexusiq": 0.0}


def test_platform_lists_apps_over_series_budget(tmp_path):
    def handler(req: httpx.Request) -> httpx.Response:
        from urllib.parse import parse_qs

        form = parse_qs(req.content.decode()) if req.content else {}
        q = dict(req.url.params).get("query", "") + "".join(form.get("query", []))
        if "union(" in q:  # the one combined gateway + budget query
            result = [
                {"metric": {"sentinel_app": "jenkins", "sentinel_q": "budget:over"}, "value": [0, "1"]},
                {"metric": {"sentinel_app": "nexusiq", "sentinel_q": "budget:over"}, "value": [0, "0"]},
                {"metric": {"sentinel_app": "jenkins", "sentinel_q": "budget:series"}, "value": [0, "25000"]},
            ]
        else:
            result = []
        return httpx.Response(200, json={"status": "success", "data": {"resultType": "vector", "result": result}})

    from sentinel.stores.metrics import MetricsClient

    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)))
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=FakeDir(), metrics=metrics))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    body = c.get("/api/platform").json()
    assert body["series_over_budget"] == [{"app": "jenkins", "series": 25000, "budget": 20000}]
    assert body["gateways"] == []
