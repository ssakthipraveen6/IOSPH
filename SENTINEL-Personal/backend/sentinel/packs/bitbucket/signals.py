SIGNALS: dict[str, str] = {'throughput': 'sum(rate(bitbucket_requests_total[5m]))', 'latency_p95_ms': 'avg(bitbucket_slow_requests)', 'error_rate': 'avg(bitbucket_pr_rejection_ratio)', 'saturation': 'avg(bitbucket_git_queue)'}
PRODUCED_BY_COLLECTOR: set[str] = {'bitbucket_git_queue', 'bitbucket_pr_rejection_ratio', 'bitbucket_requests_total', 'bitbucket_slow_requests'}
