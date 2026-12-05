from datetime import datetime, timezone
import httpx
import pytest

from sentinel.stores.metrics import MetricsClient, StoreUnavailable


def mock(payload: dict, status_code: int = 200) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=status_code, json=payload)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_instant_parses_vector():
    c = MetricsClient(
        "http://vm",
        http=mock(
            {
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [{"metric": {"host": "h1"}, "value": [1764400000, "0.5"]}],
                },
            }
        ),
    )
    s = c.instant("up")
    assert s[0].labels == {"host": "h1"}
    assert s[0].value == 0.5
    assert s[0].at.tzinfo is not None


def test_range_parses_matrix():
    c = MetricsClient(
        "http://vm",
        http=mock(
            {
                "status": "success",
                "data": {
                    "resultType": "matrix",
                    "result": [
                        {
                            "metric": {"host": "h1"},
                            "values": [[1764400000, "1.0"], [1764400060, "2.5"]],
                        }
                    ],
                },
            }
        ),
    )
    t0 = datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 29, 1, 0, tzinfo=timezone.utc)
    series = c.range("up", t0, t1, 60)
    assert len(series) == 1
    assert len(series[0].points) == 2
    assert series[0].points[1][1] == 2.5


def test_5xx_raises_store_unavailable():
    c = MetricsClient("http://vm", http=mock({"error": "boom"}, status_code=503))
    with pytest.raises(StoreUnavailable):
        c.instant("up")


def test_metrics_client_failover_to_second_node():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if "vm1" in str(request.url):
            return httpx.Response(503, json={"error": "down"})
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"resultType": "vector", "result": [{"metric": {"host": "h1"}, "value": [1764400000, "1"]}]},
            },
        )

    c = MetricsClient(["http://vm1:8428", "http://vm2:8428"], http=httpx.Client(transport=httpx.MockTransport(handler)))
    s = c.instant("up")
    assert len(s) == 1
    assert s[0].value == 1.0
    assert len(seen) == 2


def test_dead_node_skipped_on_second_call():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "vm1":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"resultType": "vector", "result": [{"metric": {"host": "h1"}, "value": [1764400000, "1"]}]},
            },
        )

    c = MetricsClient(["http://vm1:8428", "http://vm2:8428"], http=httpx.Client(transport=httpx.MockTransport(handler)))
    c.instant("up")
    c.instant("up")
    # First call tries vm1 then vm2; second call skips vm1 completely.
    assert calls == ["vm1", "vm2", "vm2"]


def test_401_does_not_mark_node_dead():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "vm1":
            return httpx.Response(401, json={"error": "unauthorized"})
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"resultType": "vector", "result": [{"metric": {"host": "h1"}, "value": [1764400000, "1"]}]},
            },
        )

    c = MetricsClient(["http://vm1:8428", "http://vm2:8428"], http=httpx.Client(transport=httpx.MockTransport(handler)))
    c.instant("up")
    c.instant("up")
    # vm1 was NOT marked dead on 401, so it is tried again on the second call.
    assert calls == ["vm1", "vm2", "vm1", "vm2"]
