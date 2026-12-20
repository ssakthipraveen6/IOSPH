# 03 — ClickHouse + Keeper (RHEL 9)
Run `pre-req/03-clickhouse-rhel/install-rhel.sh` on the 2 RHEL 9 log nodes and Keeper coordinator.
Templates live in `pre-req/03-clickhouse-rhel/{config.d,users.d,clickhouse.env.example}`.

## Air-gapped / Intranet Install
1. On an internet-connected machine, run `download-rpms.ps1` (downloads `clickhouse-common-static`, `clickhouse-server`, `clickhouse-client`, and `clickhouse-keeper` RPMs into `rpms/`).
2. Copy the `03-clickhouse-rhel` folder (including `rpms/`) to the intranet RHEL 9 VM.
3. In `/etc/sentinel/clickhouse.env`, set `RPM_DIR=/path/to/03-clickhouse-rhel/rpms` and run `sudo bash install-rhel.sh`.

## Log table additions
The gateway's ClickHouse exporter creates `sentinel.otel_logs` itself (`create_schema: true`, schema of otelcol-contrib 0.160) when it sends its first logs. SENTINEL only **adds** to it; the exporter's `CREATE TABLE IF NOT EXISTS` never undoes these:

| File | Adds |
|---|---|
| `sql/otel-logs-volume-1m.sql` | `sentinel.otel_logs_volume_1m` (`ReplicatedSummingMergeTree`, lines per minute by app, component and severity band, 30-day TTL) and the materialized view `otel_logs_volume_1m_mv` that fills it |
| `sql/otel-logs-columns.sql` | `MATERIALIZED` columns `app`, `component`, `host` (from `ResourceAttributes`) and skip indexes `idx_app` (set), `idx_component` (set), `idx_host` (bloom filter). Word search already uses the exporter's own `idx_lower_body` |

**Run once per environment (STG, then PROD), on ch1 only**, after the gateway is up:
```bash
sudo bash /path/to/03-clickhouse-rhel/sql/apply-otel-logs-additions.sh
```
- Every statement uses `ON CLUSTER sentinel` and `IF NOT EXISTS`, so ch2 gets them too and a re-run is safe.
- The rollup counts lines from a whole minute a few minutes ahead (`SINCE_DELAY_MIN`, default 5) and the script fails if the view did not reach both replicas by then. There is no back-fill: the API reads the rollup only from its first minute and counts older minutes from `otel_logs`, so the chart is the same either way.
- The new columns and indexes are filled for today and yesterday in the background (`system.mutations`); older parts compute the columns on read until they age out.
- Then set `SENTINEL_LOGS_STORED_COLUMNS=true` (API + worker) and restart both. With the setting on, log filters use the plain columns and the Logs volume chart (no text or host filter, whole-minute step) reads whole minutes from the rollup and only the edge seconds from `otel_logs`. If anything is missing, the API falls back to the map lookups by itself (checked every 10 minutes) and **Data readiness → Logs** shows `not_configured`.

**Check:**
```sql
SELECT name, type FROM system.data_skipping_indices WHERE database = 'sentinel' AND table = 'otel_logs';
SELECT name, default_kind FROM system.columns WHERE database = 'sentinel' AND table = 'otel_logs' AND name IN ('app', 'component', 'host');
SELECT min(minute), max(minute), sum(lines) FROM sentinel.otel_logs_volume_1m;
```

**Roll back** (log lines are never touched; set `SENTINEL_LOGS_STORED_COLUMNS=false` first and restart API + worker):
```sql
DROP VIEW IF EXISTS sentinel.otel_logs_volume_1m_mv ON CLUSTER sentinel SYNC;
DROP TABLE IF EXISTS sentinel.otel_logs_volume_1m ON CLUSTER sentinel SYNC;
ALTER TABLE sentinel.otel_logs ON CLUSTER sentinel DROP INDEX IF EXISTS idx_app, DROP INDEX IF EXISTS idx_component, DROP INDEX IF EXISTS idx_host;
ALTER TABLE sentinel.otel_logs ON CLUSTER sentinel DROP COLUMN IF EXISTS app, DROP COLUMN IF EXISTS component, DROP COLUMN IF EXISTS host;
```
Tested on ClickHouse 23.3.16.7 with a replicated `sentinel` cluster: apply, re-apply, roll back, apply again; the volume chart from the rollup equalled counting `otel_logs` in every case (app, component, scope, level, 1/5-minute steps, 3 days).
