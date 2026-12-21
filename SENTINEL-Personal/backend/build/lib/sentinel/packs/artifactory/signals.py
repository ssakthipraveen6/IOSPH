"""Metrics produced outside the base HTTP poll fixture (e.g. direct S3 binary-store job)."""

PRODUCED_BY_COLLECTOR = {
    "s3_bucket_reachable",
    "s3_list_ok",
    "s3_request_ms",
}
