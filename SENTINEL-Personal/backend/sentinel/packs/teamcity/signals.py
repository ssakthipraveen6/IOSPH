SIGNALS: dict[str, str] = {'throughput': 'sum(rate(teamcity_builds_total[5m]))', 'latency_p95_ms': 'avg(teamcity_build_duration_ms)', 'error_rate': 'avg(teamcity_failed_builds)', 'saturation': 'avg(teamcity_build_queue)'}
PRODUCED_BY_COLLECTOR: set[str] = {'teamcity_build_duration_ms', 'teamcity_builds_total', 'teamcity_failed_builds'}
