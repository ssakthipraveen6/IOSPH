SIGNALS: dict[str, str] = {'throughput': 'sum(rate(http_requests_total[5m]))', 'latency_p95_ms': 'avg(url_response_ms)', 'error_rate': 'sum(rate(http_requests_total{status=~"5.."}[5m]))', 'saturation': 'avg(cpu_used_pct)'}
PRODUCED_BY_COLLECTOR: set[str] = {'cpu_used_pct', 'http_requests_total', 'url_response_ms', 'url_up'}
