from sentinel.packs.base import KeySignal

KEY_SIGNALS: list[KeySignal] = [
    KeySignal(
        id="queue_length",
        title="Queue length",
        promql='sum(jenkins_queue_length{sentinel_app="%s"})',
        unit="items",
        warn=25,
        crit=50,
    ),
    KeySignal(
        id="longest_queue_wait",
        title="Longest queue wait",
        promql='max(jenkins_queue_oldest_seconds{sentinel_app="%s"})',
        unit="s",
        warn=300,
        crit=900,
    ),
    KeySignal(
        id="busy_executors_pct",
        title="Busy executors %",
        promql='100 * sum(jenkins_busy_executors{sentinel_app="%s"}) / clamp_min(sum(jenkins_total_executors{sentinel_app="%s"}), 1)',
        unit="%",
        warn=85,
        crit=95,
    ),
    KeySignal(
        id="agents_online_pct",
        title="Agents online vs expected",
        promql='100 * sum(sentinel_group_members{sentinel_app="%s",state=~"online|idle|busy"}) / clamp_min(sum(sentinel_group_expected{sentinel_app="%s"}), 1)',
        unit="%",
        direction="lower_is_worse",
        warn=90,
        crit=75,
    ),
    KeySignal(
        id="build_failure_rate_1h",
        title="Build failure rate (1 h)",
        promql='avg_over_time(jenkins_build_failure_rate{sentinel_app="%s"}[1h]) * 100',
        unit="%",
        warn=15,
        crit=30,
    ),
    KeySignal(
        id="controller_heap_pct",
        title="Controller heap %",
        promql='max(jvm_memory_used_bytes{sentinel_app="%s",area="heap"} / clamp_min(jvm_memory_max_bytes{sentinel_app="%s",area="heap"}, 1)) * 100',
        unit="%",
        warn=80,
        crit=90,
    ),
]

SIGNALS: dict[str, str] = {
    "throughput": 'sum(rate(jenkins_builds_total[5m]))',
    "latency_p95_ms": 'avg(jenkins_build_duration_ms)',
    "error_rate": 'avg(jenkins_build_failure_rate)',
    "saturation": 'sum(jenkins_busy_executors) / clamp_min(sum(jenkins_total_executors), 1)',
}

PRODUCED_BY_COLLECTOR: set[str] = {
    "jenkins_build_duration_ms",
    "jenkins_build_failure_rate",
    "jenkins_builds_total",
    "jenkins_controller_up",
    "jenkins_controllers_total",
    "jenkins_controllers_online",
    "jenkins_queue_by_label",
    "jenkins_agents_online",
}
