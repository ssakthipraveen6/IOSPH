SIGNALS: dict[str, str] = {'throughput': 'sum(rate(fortify_scans_total[5m]))', 'latency_p95_ms': 'avg(fortify_scan_duration_ms)', 'error_rate': 'avg(fortify_failed_scans)', 'saturation': 'avg(fortify_scan_queue)'}
PRODUCED_BY_COLLECTOR: set[str] = {'fortify_failed_scans', 'fortify_scan_duration_ms', 'fortify_scan_queue', 'fortify_scans_total'}
