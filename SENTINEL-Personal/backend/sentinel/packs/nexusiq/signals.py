SIGNALS: dict[str, str] = {'throughput': 'sum(rate(nexusiq_evals_total[5m]))', 'latency_p95_ms': 'avg(nexusiq_eval_ms)', 'error_rate': 'sum(rate(nexusiq_eval_errors_total[5m]))', 'saturation': 'avg(nexusiq_scan_ms)'}
PRODUCED_BY_COLLECTOR: set[str] = {'nexusiq_eval_errors_total', 'nexusiq_eval_ms', 'nexusiq_evals_total', 'nexusiq_scan_ms'}
