SIGNALS: dict[str, str] = {'throughput': 'sum(rate(artifactory_requests_total[5m]))', 'latency_p95_ms': 'avg(artifactory_request_latency_ms)', 'error_rate': 'sum(rate(artifactory_5xx_total[5m]))', 'saturation': 'avg(artifactory_storage_used_pct)'}
PRODUCED_BY_COLLECTOR: set[str] = {'artifactory_5xx_total', 'artifactory_request_latency_ms', 'artifactory_requests_total'}
