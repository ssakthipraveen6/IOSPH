"""Host screens read OpenTelemetry utilization ratios with or without the remote-write suffix."""
from datetime import datetime, timezone

from sentinel.api.hosts import CPU_UTIL, _pct, cpu_busy_by_host_and_core, mem_used_by_host
from sentinel.stores.metrics import Sample

NOW = datetime.now(timezone.utc)


def s(name, value, **labels):
    return Sample(name=name, labels=labels, value=value, at=NOW)


def test_ratio_becomes_percent_and_percent_stays():
    assert _pct(0.42) == 42.0
    assert _pct(42.5) == 42.5


def test_cpu_busy_is_everything_but_idle_per_core():
    samples = [
        s("system_cpu_utilization_ratio", 0.30, host_name="h1", cpu="cpu0", state="user"),
        s("system_cpu_utilization_ratio", 0.10, host_name="h1", cpu="cpu0", state="system"),
        s("system_cpu_utilization_ratio", 0.60, host_name="h1", cpu="cpu0", state="idle"),
        s("system_cpu_utilization_ratio", 0.05, host_name="h1", cpu="cpu1", state="user"),
        s("system_cpu_utilization_ratio", 0.95, host_name="h1", cpu="cpu1", state="idle"),
    ]
    assert cpu_busy_by_host_and_core(samples) == {"h1": {"cpu0": 40.0, "cpu1": 5.0}}


def test_memory_uses_the_used_state():
    samples = [
        s("system_memory_utilization_ratio", 0.61, host_name="h1", state="used"),
        s("system_memory_utilization_ratio", 0.30, host_name="h1", state="free"),
    ]
    assert mem_used_by_host(samples) == {"h1": 61.0}


def test_query_accepts_both_metric_spellings():
    assert "system_cpu_utilization(_ratio)?" in CPU_UTIL
