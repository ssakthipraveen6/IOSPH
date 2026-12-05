from datetime import datetime, timezone

from fastapi.testclient import TestClient

from sentinel.config import Settings
from sentinel.logging_setup import ApiMetricsFlusher
from sentinel.main import create_app


class ListWriter:
    def __init__(self):
        self.samples = []

    def write(self, samples):
        self.samples.extend(samples)


def test_api_metrics_use_route_templates_and_flush_with_instance(tmp_path):
    (tmp_path / "apps").mkdir()
    app = create_app(Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:"))
    c = TestClient(app)
    c.get("/api/problems/p-1/similar")
    c.get("/api/problems/p-2/similar")
    c.get("/some/ui/page")
    paths = {k[1] for k in app.state.api_metrics.requests_total}
    assert paths == {"/api/problems/{prob_id}/similar"}

    w = ListWriter()
    f = ApiMetricsFlusher(app.state.api_metrics, w, instance="node-a", interval_s=3600)
    n = f.flush(datetime(2026, 12, 4, tzinfo=timezone.utc))
    assert n == len(w.samples) > 0
    assert all(s.labels["instance"] == "node-a" for s in w.samples)
    totals = [s for s in w.samples if s.name == "sentinel_api_requests_total"]
    assert sum(s.value for s in totals) == 2


def test_flusher_thread_starts_and_stops():
    from sentinel.logging_setup import ApiMetricsCollector

    col = ApiMetricsCollector()
    col.record("GET", "/api/x", 200, 5.0)
    w = ListWriter()
    f = ApiMetricsFlusher(col, w, instance="n", interval_s=3600)
    f.start()
    f.stop()  # stop flushes what is left
    assert any(s.name == "sentinel_api_requests_total" for s in w.samples)
    assert f._thread is None
