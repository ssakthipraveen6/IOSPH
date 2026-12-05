from datetime import datetime, timezone
import httpx
import pytest

from sentinel.collect.pollers.nas import RestNasClient, SnmpNasClient, poll_nas
from sentinel.errors import NotConfigured
from sentinel.inventory.models import Component
from sentinel.stores.metrics import Sample


def by_name(samples: list[Sample]) -> dict[str, Sample]:
    return {s.name: s for s in samples}


def test_snmp_nas_capacity():
    fixture = {
        "capacity_bytes": 10_000_000_000,
        "used_bytes": 4_000_000_000,
        "latency_ms": 2.1,
        "read_p95_ms": 3.2,
        "write_p95_ms": 4.5,
        "iops": 1200.0,
    }
    client = SnmpNasClient(fetcher=lambda host: fixture)
    comp = Component(id="nas", kind="nas_share", name="NAS", owner_group="storage", hosts=["nas01"])
    s = by_name(poll_nas(comp, client, now=datetime(2026, 11, 29, tzinfo=timezone.utc)))
    assert s["nas_capacity_bytes"].value == 10_000_000_000
    assert s["nas_used_bytes"].value == 4_000_000_000
    assert s["nas_iops"].value == 1200.0


def test_rest_nas_client_and_unconfigured_snmp():
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"capacity_bytes": 5000, "used_bytes": 2500, "iops": 300.0},
        )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    rest = RestNasClient("https://nas-api.local", http=http)
    comp = Component(id="nas", kind="nas_share", name="NAS", owner_group="storage", hosts=["nas01"])
    s = by_name(poll_nas(comp, rest, now=datetime(2026, 11, 29, tzinfo=timezone.utc)))
    assert s["nas_capacity_bytes"].value == 5000.0
    assert s["nas_used_bytes"].value == 2500.0

    with pytest.raises(NotConfigured):
        poll_nas(comp, SnmpNasClient())
