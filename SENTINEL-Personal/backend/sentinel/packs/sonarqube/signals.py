SIGNALS: dict[str, str] = {'throughput': 'sum(rate(sonarqube_ce_tasks_total[5m]))', 'latency_p95_ms': 'avg(sonarqube_ce_pending_ms)', 'error_rate': 'avg(sonarqube_ce_failures)', 'saturation': 'avg(sonarqube_ce_queue)'}
PRODUCED_BY_COLLECTOR: set[str] = {'sonarqube_ce_tasks_total'}
