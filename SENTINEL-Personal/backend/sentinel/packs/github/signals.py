SIGNALS: dict[str, str] = {'throughput': 'sum(rate(github_api_requests_total[5m]))', 'latency_p95_ms': 'avg(github_api_latency_ms)', 'error_rate': 'avg(github_webhook_failures)', 'saturation': 'avg(github_actions_queue)'}
PRODUCED_BY_COLLECTOR: set[str] = {'github_actions_queue', 'github_api_latency_ms', 'github_api_requests_total', 'github_webhook_failures'}
