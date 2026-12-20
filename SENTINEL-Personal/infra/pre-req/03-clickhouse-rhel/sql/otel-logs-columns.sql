-- SENTINEL: plain app/component/host columns and skip indexes on sentinel.otel_logs.
-- Run by apply-otel-logs-additions.sh (after the gateway has created the table). Safe to run
-- again (IF NOT EXISTS). The exporter's own CREATE TABLE IF NOT EXISTS never undoes these.
-- Roll back (safe, the log lines stay): README.md "Log table additions".

-- Plain columns for app, component and host. MATERIALIZED: filled on insert; older parts
--    compute them on read until MATERIALIZE COLUMN has run (the apply script does the last 2 days).
ALTER TABLE sentinel.otel_logs ON CLUSTER sentinel
    ADD COLUMN IF NOT EXISTS app LowCardinality(String) MATERIALIZED ResourceAttributes['sentinel.app'] CODEC(ZSTD(1)),
    ADD COLUMN IF NOT EXISTS component LowCardinality(String) MATERIALIZED ResourceAttributes['sentinel.component'] CODEC(ZSTD(1)),
    ADD COLUMN IF NOT EXISTS host LowCardinality(String) MATERIALIZED ResourceAttributes['host.name'] CODEC(ZSTD(1));

-- Skip indexes so app/component/host filters read fewer granules.
--    (The exporter already creates idx_lower_body for word search; nothing to add for Body.)
ALTER TABLE sentinel.otel_logs ON CLUSTER sentinel
    ADD INDEX IF NOT EXISTS idx_app app TYPE set(100) GRANULARITY 4,
    ADD INDEX IF NOT EXISTS idx_component component TYPE set(1000) GRANULARITY 4,
    ADD INDEX IF NOT EXISTS idx_host host TYPE bloom_filter(0.01) GRANULARITY 4;
