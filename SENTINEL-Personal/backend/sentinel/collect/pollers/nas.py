from collections.abc import Callable
from datetime import datetime, timezone
from typing import Protocol

import httpx

from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.errors import NotConfigured
from sentinel.inventory.models import Component
from sentinel.net import make_client
from sentinel.stores.metrics import Sample


class NasClient(Protocol):
    """Protocol for querying NAS capacity and performance."""

    def fetch(self, host: str) -> dict[str, float]: ...


HR_STORAGE_ENTRY = "1.3.6.1.2.1.25.2.3.1"  # HOST-RESOURCES-MIB hrStorageEntry
_DISK_TYPES = {"1.3.6.1.2.1.25.2.1.4", "1.3.6.1.2.1.25.2.1.10"}  # hrStorageFixedDisk, hrStorageNetworkDisk


def hr_storage_capacity(table: dict[str, object], volumes: list[str] | tuple[str, ...] = ()) -> dict[str, float]:
    """capacity_bytes and used_bytes from a walk of hrStorageEntry.

    volumes: storage names to count: a mount point ("/export/data") or a drive ("D:" or "D:\\");
    empty = every fixed and network disk.
    """
    rows: dict[str, dict[int, object]] = {}
    for oid, val in table.items():
        rest = oid[len(HR_STORAGE_ENTRY) + 1:].split(".", 1)
        if len(rest) == 2 and rest[0].isdigit():
            rows.setdefault(rest[1], {})[int(rest[0])] = val
    wanted = [v.casefold() for v in volumes]
    capacity = used = 0.0
    matched = 0
    for row in rows.values():
        descr = str(row.get(3) or "")
        if wanted:
            # Linux: the mount point ("/export/data"); Windows: "D:\\ Label:Data  Serial ..." matches "D:\\" or "D:".
            key = descr.casefold()
            first = key.split(" ", 1)[0]
            if not {key, first, first.rstrip("\\")} & set(wanted):
                continue
        elif str(row.get(2) or "") not in _DISK_TYPES:
            continue

        def unsigned(v: object) -> int:
            # Integer32 columns wrap on very large volumes; read them as unsigned.
            n = int(v) if isinstance(v, int) else 0
            return n + 2**32 if n < 0 else n

        unit = unsigned(row.get(4))
        capacity += unsigned(row.get(5)) * unit
        used += unsigned(row.get(6)) * unit
        matched += 1
    if not matched:
        raise NotConfigured(
            "no matching volume in the NAS's hrStorageTable" + (f" (volumes: {', '.join(volumes)})" if volumes else "")
        )
    return {"capacity_bytes": capacity, "used_bytes": used}


class SnmpNasClient:
    """NAS capacity over SNMP v2c (HOST-RESOURCES-MIB hrStorageTable). No latency or IOPS."""

    def __init__(
        self,
        fetcher: Callable[[str], dict[str, float]] | None = None,
        community: str | None = None,
        host: str | None = None,
        port: int = 161,
        volumes: list[str] | None = None,
        walker: Callable[[str], dict[str, object]] | None = None,
    ) -> None:
        self._fetcher = fetcher
        self.community = community
        # The filer to ask; the component's hosts hold the export path, not the filer.
        self.host = host
        self.port = port
        self.volumes = list(volumes or [])
        self._walker = walker

    def fetch(self, host: str) -> dict[str, float]:
        if self._fetcher is not None:
            return self._fetcher(host)
        target = self.host or host
        if self._walker is not None:
            table = self._walker(target)
        elif self.community:
            from sentinel.collect.snmp import SnmpV2c

            table = SnmpV2c(target, self.community, port=self.port).walk(HR_STORAGE_ENTRY)
        else:
            raise NotConfigured("SNMP NAS polling is not configured")
        return hr_storage_capacity(table, self.volumes)


class RestNasClient:
    """REST NAS client for vendor JSON capacity/latency endpoints."""

    def __init__(self, base_url: str, http: httpx.Client | None = None, headers: dict[str, str] | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self._http = http or make_client(timeout=10.0)
        self._headers = headers or {}

    def fetch(self, host: str) -> dict[str, float]:
        resp = self._http.get(f"{self.base_url}/api/storage/volumes", params={"host": host}, headers=self._headers)
        resp.raise_for_status()
        return resp.json()


def poll_nas(
    component: Component,
    client: NasClient,
    now: datetime | None = None,
    breakers: BreakerRegistry | None = None,
) -> list[Sample]:
    """Poll NAS metrics for a component."""
    ts = now or datetime.now(timezone.utc)
    host = component.hosts[0] if component.hosts else component.name

    def _run() -> list[Sample]:
        data = client.fetch(host)
        labels = {"sentinel_component": component.id, "host": host}
        mapping = {
            "capacity_bytes": "nas_capacity_bytes",
            "used_bytes": "nas_used_bytes",
            "latency_ms": "nas_latency_ms",
            "read_p95_ms": "nas_read_p95_ms",
            "write_p95_ms": "nas_write_p95_ms",
            "iops": "nas_iops",
        }
        return [
            Sample(labels=dict(labels), value=float(data[key]), at=ts, name=metric)
            for key, metric in mapping.items()
            if key in data
        ]

    if breakers is not None:
        return breakers.run("nas", host, component, ts, _run)
    return _run()
