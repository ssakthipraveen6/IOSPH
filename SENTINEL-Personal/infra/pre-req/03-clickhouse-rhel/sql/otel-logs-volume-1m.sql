-- SENTINEL: lines per minute by app, component and level (Logs volume chart).
-- Run by apply-otel-logs-additions.sh, which fills in the rollup start (a few minutes ahead) and checks
-- the view exists on every replica before that time. Safe to run again (IF NOT EXISTS).
-- Roll back (safe, the log lines stay): README.md "Log table additions".

-- sev is the OTel severity band start (TRACE 1, DEBUG 5, INFO 9, WARN 13, ERROR 17, FATAL 21);
-- lines without SeverityNumber use the text (same synonyms as stores/logs.py LEVEL_SYNONYMS);
-- 0 = unknown level.
CREATE TABLE IF NOT EXISTS sentinel.otel_logs_volume_1m ON CLUSTER sentinel
(
    minute DateTime CODEC(Delta(4), ZSTD(1)),
    app LowCardinality(String),
    component LowCardinality(String),
    sev UInt8,
    lines UInt64
)
ENGINE = ReplicatedSummingMergeTree
PARTITION BY toDate(minute)
ORDER BY (app, component, sev, minute)
TTL minute + toIntervalDay(30);

-- Only lines at or after the rollup start go into the rollup, so late or buffered older lines
-- never make a minute before it look complete. The API reads the rollup only from its
-- first minute onwards and counts older minutes from otel_logs as before (no back-fill needed).
CREATE MATERIALIZED VIEW IF NOT EXISTS sentinel.otel_logs_volume_1m_mv ON CLUSTER sentinel
TO sentinel.otel_logs_volume_1m
AS SELECT
    toStartOfMinute(Timestamp) AS minute,
    ResourceAttributes['sentinel.app'] AS app,
    ResourceAttributes['sentinel.component'] AS component,
    toUInt8(multiIf(
        SeverityNumber >= 21, 21,
        SeverityNumber >= 17, 17,
        SeverityNumber >= 13, 13,
        SeverityNumber >= 9, 9,
        SeverityNumber >= 5, 5,
        SeverityNumber >= 1, 1,
        upper(SeverityText) IN ('FATAL', 'CRITICAL'), 21,
        upper(SeverityText) IN ('ERR', 'ERROR'), 17,
        upper(SeverityText) IN ('WARN', 'WARNING'), 13,
        upper(SeverityText) IN ('INFO'), 9,
        upper(SeverityText) IN ('DEBUG'), 5,
        upper(SeverityText) IN ('TRACE'), 1,
        0)) AS sev,
    count() AS lines
FROM sentinel.otel_logs
WHERE Timestamp >= toDateTime64('__SINCE__', 9, 'UTC')
GROUP BY minute, app, component, sev;
