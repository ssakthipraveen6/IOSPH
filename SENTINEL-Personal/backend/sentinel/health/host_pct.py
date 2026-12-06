"""Host CPU, memory and disk as percent, from the agent's OpenTelemetry host metrics.

Agents push ``hostmetrics`` over OTLP; the gateway's Prometheus remote write names them
``system_cpu_time_seconds_total``, ``system_cpu_utilization_ratio``,
``system_memory_utilization_ratio`` and ``system_filesystem_utilization_ratio``
(collector 0.160 sends CPU time without a per-core ``cpu`` label).

Health rules, Capacity, At risk and the app pages read the simpler percent series
``cpu_used_pct``, ``cpu_10m_pct``, ``mem_used_pct`` and ``disk_used_pct`` (per ``mount``).
``derive_host_pct`` writes them once a minute (from the ``evaluate_status`` job), keeping
the host, app and component labels so the PROD/STG scope still applies.
"""

from __future__ import annotations

import logging
from datetime import datetime

from sentinel.stores.metrics import Sample, StoreUnavailable

logger = logging.getLogger(__name__)

CPU_UTIL = '{__name__=~"system_cpu_utilization(_ratio)?"'
CPU_TIME = '{__name__=~"system_cpu_time(_seconds_total)?"'
MEM_UTIL = '{__name__=~"system_memory_utilization(_ratio)?",state="used"}'
# Pseudo and read-only file systems (squashfs images, ISO mounts) are always 100% full and
# would otherwise top every "fullest disk" list and fire disk alerts.
FS_UTIL = '{__name__=~"system_filesystem_utilization(_ratio)?",type!~"tmpfs|devtmpfs|squashfs|overlay|iso9660|udf",mode!="ro"}'

# Agents push over OTLP, so the Prometheus ``up`` series exists only for scraped targets.
# A host also counts as up while its agent's host metrics keep arriving (5 min lookback).
HOST_METRICS = '{__name__=~"system_cpu_time(_seconds_total)?|system_memory_usage(_bytes)?|system_memory_utilization(_ratio)?"}'


def host_up_query(by: str = "host_name, host") -> str:
    """1 per host that is up: a scraped ``up``, else host metrics seen in the last 5 minutes."""
    return f"max by ({by}) (up) or max by ({by}) (present_over_time({HOST_METRICS}[5m]))"


def one_host_up_query(host: str) -> str:
    """The same for one host (``host`` or ``host_name`` label)."""
    return (
        f'max(up{{host="{host}"}}) or max(up{{host_name="{host}"}}) or '
        f'max(present_over_time({HOST_METRICS[:-1]},host_name="{host}"}}[5m]))'
    )


def cpu_busy_query(by: str = "host_name, host", window: str = "5m") -> str:
    """Busy CPU percent: the utilization gauge first, else idle seconds over all CPU seconds.

    The second form is right with or without a per-core ``cpu`` label. In PromQL ``-`` binds
    tighter than ``or``, so this reads ``100 * ((1 - util) or (1 - idle/all))``.
    """
    util = f'{CPU_UTIL},state="idle"}}'
    if window != "5m":
        util = f"avg_over_time({util}[{window}])"
    return (
        f"100 * (1 - avg by ({by}) ({util}) or "
        f'1 - sum by ({by}) (rate({CPU_TIME},state="idle"}}[{window}])) '
        f"/ sum by ({by}) (rate({CPU_TIME}}}[{window}])))"
    )


HOST_UP_QUERY = host_up_query()
HOST_CPU_BUSY_QUERY = cpu_busy_query()

_BY = "host_name, sentinel_app, sentinel_component"
_KEEP = ("host_name", "sentinel_app", "sentinel_component")


def derive_host_pct(metrics, writer, now: datetime) -> int:
    """Write cpu_used_pct, cpu_10m_pct, mem_used_pct and disk_used_pct; returns the series count."""
    if metrics is None or writer is None:
        return 0
    queries = {
        "cpu_used_pct": cpu_busy_query(_BY),
        "cpu_10m_pct": cpu_busy_query(_BY, window="10m"),
        "mem_used_pct": f"100 * max by ({_BY}) ({MEM_UTIL})",
        "disk_used_pct": f"100 * max by ({_BY}, mountpoint) ({FS_UTIL})",
    }
    out: list[Sample] = []
    for name, query in queries.items():
        try:
            samples = metrics.instant(query)
        except StoreUnavailable as exc:
            logger.warning("derive_host_pct: %s unavailable: %s", name, exc)
            continue
        for s in samples:
            host = s.labels.get("host_name") or s.labels.get("host")
            if not host:
                continue
            labels = {k: s.labels[k] for k in _KEEP if s.labels.get(k)}
            labels["host"] = host
            if s.labels.get("mountpoint"):
                labels["mount"] = s.labels["mountpoint"]
            value = float(s.value)
            if value != value:  # NaN (no CPU seconds yet)
                continue
            value = max(0.0, min(100.0, value))
            out.append(Sample(labels=labels, value=round(value, 2), at=now, name=name))
    if out:
        writer.write(out)
    return len(out)
