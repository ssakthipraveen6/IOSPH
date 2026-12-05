import httpx

from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.stores.metrics import MetricsClient, Sample
from datetime import datetime, timezone


def test_metrics_client_and_writer_send_bearer_tokens():
    seen_read = []
    seen_write = []

    def read_handler(req: httpx.Request) -> httpx.Response:
        seen_read.append(req.headers.get("Authorization", ""))
        return httpx.Response(200, json={"status": "success", "data": {"result": []}})

    def write_handler(req: httpx.Request) -> httpx.Response:
        seen_write.append(req.headers.get("Authorization", ""))
        return httpx.Response(204)

    mc = MetricsClient(
        ["https://vm.local:8428"],
        http=httpx.Client(transport=httpx.MockTransport(read_handler)),
        token="read-tok",
    )
    mc.instant("up")
    assert seen_read == ["Bearer read-tok"]

    mw = MetricWriter(
        ["https://vm.local:8428"],
        http=httpx.Client(transport=httpx.MockTransport(write_handler)),
        token="write-tok",
    )
    mw.write([Sample(name="up", labels={}, value=1.0, at=datetime.now(timezone.utc))])
    assert seen_write == ["Bearer write-tok"]


def test_metrics_client_and_writer_send_victoria_basic_auth():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.headers.get("Authorization", ""))
        if req.method == "GET":
            return httpx.Response(200, json={"status": "success", "data": {"result": []}})
        return httpx.Response(204)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    MetricsClient(["https://vm.local:8428"], http=client, auth=("sentinel", "pw")).instant("up")
    MetricWriter(["https://vm.local:8428"], http=client, auth=("sentinel", "pw")).write(
        [Sample(name="up", labels={}, value=1.0, at=datetime.now(timezone.utc))]
    )
    assert seen == ["Basic c2VudGluZWw6cHc=", "Basic c2VudGluZWw6cHc="]


def test_settings_has_separate_clickhouse_reader_and_writer():
    s = Settings()
    assert s.victoria_password_secret
    assert s.clickhouse_read_user != s.clickhouse_write_user
