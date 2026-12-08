from datetime import datetime, timedelta, timezone
from pathlib import Path

from sentinel.demo.guard import EnvGuardedMetrics
from sentinel.demo.metrics import DemoMetricsClient
from sentinel.envscope import current_env

DEMO_INV = Path(__file__).resolve().parents[3] / "fixtures/inventory-demo"


def test_demo_metrics_client_instant_and_range():
    client = DemoMetricsClient(DEMO_INV)
    samples = client.instant("cpu_used_pct")
    assert len(samples) > 0
    assert all(s.labels.get("sentinel_env") == "stg_demo" for s in samples)

    by_name = client.instant_by_name(["cpu_used_pct", "mem_used_pct"])
    assert len(by_name["cpu_used_pct"]) > 0
    assert len(by_name["mem_used_pct"]) > 0

    now = datetime.now(timezone.utc)
    series = client.range("cpu_used_pct", now - timedelta(minutes=30), now, step_seconds=300)
    assert len(series) > 0
    assert len(series[0].points) >= 2


def test_env_guarded_metrics_routes_stg_demo_to_demo_client():
    class FailingReal:
        def instant(self, query, extra_filters=None):
            raise AssertionError("Real store should not be called in stg_demo")

    demo = DemoMetricsClient(DEMO_INV)
    guarded = EnvGuardedMetrics(FailingReal(), demo_metrics=demo)
    tok = current_env.set("stg_demo")
    try:
        samples = guarded.instant("cpu_used_pct")
        assert len(samples) > 0
    finally:
        current_env.reset(tok)


def test_demo_metrics_keeps_by_labels_name_regex_and_or():
    """Apps and Hosts read these query shapes; collapsing them showed 'No data' in DEMO."""
    client = DemoMetricsClient(DEMO_INV)
    status = client.instant("max by (sentinel_component) (sentinel_component_status)")
    assert len(status) > 1 and all("sentinel_component" in s.labels for s in status)
    mem = client.instant('max by (host_name, host) ({__name__=~"system_memory_utilization(_ratio)?",state="used"})')
    assert mem and all("host_name" in s.labels or "host" in s.labels for s in mem)
    seen = client.instant('count({host="no-such-host"}) or count({host_name="demo-art-app-01"})')
    assert len(seen) == 1 and seen[0].value > 0


def test_demo_metrics_hosts_cpu_query_gives_busy_percent_per_host():
    """The Hosts page CPU column: 100 * (1 - avg(rate(idle cpu seconds))) must be a 0-100 busy % per host."""
    client = DemoMetricsClient(DEMO_INV)
    q = '100 * (1 - avg by (host_name, host) (rate({__name__=~"system_cpu_time(_seconds_total)?",state="idle"}[5m])))'
    cpu = client.instant(q)
    assert len(cpu) > 1 and all("host_name" in s.labels for s in cpu)
    assert all(0.0 <= s.value <= 100.0 for s in cpu)
    assert len({s.labels["host_name"] for s in cpu}) == len(cpu)


def test_demo_metrics_ratio_times_100_is_a_percent():
    client = DemoMetricsClient(DEMO_INV)
    mem = client.instant('max({__name__=~"system_memory_utilization(_ratio)?",state="used",host_name="demo-art-app-01"}) * 100')
    assert len(mem) == 1 and 1.0 < mem[0].value <= 100.0


def test_demo_metrics_extra_filters_are_alternatives_and_rate_is_per_second():
    """extra_filters[] are ORed like VictoriaMetrics; rate() of a byte counter is a sane bytes/s, not the raw total."""
    from datetime import datetime, timedelta, timezone

    client = DemoMetricsClient(DEMO_INV)
    filters = ['{sentinel_component=~"__none__"}', '{sentinel_component="",host_name=~"demo-art-app-01"}']
    now = datetime.now(timezone.utc)
    series = client.range(
        'max({__name__=~"system_memory_utilization(_ratio)?",state="used",host_name="demo-art-app-01"}) * 100',
        now - timedelta(hours=1), now, 60, extra_filters=filters,
    )
    assert series and len(series[0].points) > 1
    net = client.instant('sum(rate({__name__=~"system_network_io(_bytes_total)?",host_name="demo-art-app-01"}[5m]))')
    assert net and 0 < net[0].value < 1e10


def test_demo_values_file_drives_host_numbers():
    """demo/sample-metrics-snapshot.json is the editable source of DEMO host values."""
    from sentinel.demo.catalog import _pinned_hosts

    pinned = _pinned_hosts()
    assert "demo-jnk-ctl-01" in pinned
    want = pinned["demo-jnk-ctl-01"]["mem_pct"]
    client = DemoMetricsClient(DEMO_INV)
    got = client.instant('max({__name__=~"system_memory_utilization(_ratio)?",state="used",host_name="demo-jnk-ctl-01"}) * 100')
    assert got and abs(got[0].value - want) <= 1.5
