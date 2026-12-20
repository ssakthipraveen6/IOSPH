# SENTINEL Production Operations Runbook

## 1. Service Management (Windows)
- `sentinel-api` — HTTPS FastAPI + React UI on `:8443` behind Avi VIP
- `sentinel-worker` — Background polling, alerting, correlation, and ITSM sync
- `victoriametrics` — Time-series store on `:8428` (TLS + bearer/basic auth)
- `otelcol-gateway` — OpenTelemetry gateway: agents send to `:4318`, Avi syslog to `:5514`; writes metrics to VictoriaMetrics and logs to ClickHouse

```powershell
Get-Service sentinel-api, sentinel-worker, victoriametrics, otelcol-gateway
Restart-Service sentinel-api
```

## 2. Health & Pre-flight Checks
```powershell
cd "C:\sentinel\current\backend"
..\venv\Scripts\python.exe -m sentinel.cli doctor
..\venv\Scripts\python.exe -m sentinel.cli smoke --url https://sentinel.corp.local
```
- `/livez` — Process liveness (200 OK)
- `/readyz` — PostgreSQL + VictoriaMetrics readiness (200 OK or 503)

## 3. Logs
Structured JSON logs are written to `SENTINEL_LOG_DIR` (`sentinel-api.log`, `sentinel-worker.log`), rotated at 50 MB x 10 files, with `request_id` correlation (`X-Request-ID` header).

## 4. Upgrade & Rollback
```powershell
.\pre-req\01-windows-services\upgrade.ps1
# If smoke check fails:
.\pre-req\01-windows-services\upgrade.ps1 -Rollback
```

`upgrade.ps1` and `install.ps1` run the database migrations (`alembic upgrade head`). If you copy files by hand instead, run it yourself. It reads `C:\sentinel\config\sentinel.env` by itself (or the file in `SENTINEL_CONFIG_FILE`) and the database password from CyberArk, like the services:
```powershell
cd "C:\sentinel\current\backend"
..\venv\Scripts\python.exe -m alembic upgrade head
```

Migration `0030_alerts_open_component` builds an index on `alerts` with `CREATE INDEX CONCURRENTLY`: alerts keep being written while it builds, and it runs outside a transaction. If the upgrade is stopped half way, just run `alembic upgrade head` again: it drops the unfinished (invalid) index and builds it again.

Migration `0031_alert_noise` adds `alerts.noise` (`BOOLEAN NOT NULL DEFAULT false`) for alert precision tracking (`Ack as noise` in Alerts and the **Alert precision** tile on Leadership). Always run `alembic upgrade head` after deploying.

## 5. Data retention
The worker job `purge_history` runs every day at 01:30 UTC:
- It deletes closed problems, ended alerts, changes, finished requests, fix runs, ended maintenance windows, host file changes and closed CVE findings that are older than `SENTINEL_RETENTION_DAYS` (default 180).
- It deletes audit events older than `SENTINEL_AUDIT_RETENTION_DAYS` (default 365). Before deleting them, it copies them to `<SENTINEL_ARCHIVE_DIR>\audit\audit-<date>.jsonl.gz`. If the NAS can't be reached, nothing is deleted and the job tries again the next night.
- It never deletes open items.

The job `stuck_runs` runs every 5 minutes. It marks a fix run as failed when the run has shown "running" for more than 2 hours, which happens when the API restarted during the run.

## 6. Background jobs
Inventory YAML and hosts files are picked up within a minute by the worker and the API; **Inventory → Reload now** does it at once. A file with an error keeps its last good version and shows the error on the Inventory page.

**Platform health** lists each job with its state, how long its last run took, and how often it was skipped because the previous run was still going. If a job is skipped again and again, it is hanging. The usual cause is a slow outside system, such as ServiceNow, Jenkins or the NAS.

Apps are polled side by side (`SENTINEL_PACK_POLL_WORKERS`, default 6), so one slow app no longer delays the others. Interval jobs start up to `SENTINEL_POLL_JITTER_PCT` (20 %) later than their interval so they do not all fire together.

**Ingest gateway** on Platform health shows each site's send queue, failed sends per second and refused items per second, read from the gateway's own metrics. "Check" means the queue is over 80 % full or sends are failing: look at the gateway log and whether VictoriaMetrics and ClickHouse are reachable from that VM.

**Too many metric series** on Platform health names an app whose series count passed `SENTINEL_SERIES_BUDGET_PER_APP` (default 20,000, counted daily at 03:15 UTC). The usual cause is a label with too many values, such as a build or request id.

**Expiry ladder alerts.** Credentials and certificates with `sentinel_credential_days_left` raise one alert per step of `SENTINEL_EXPIRY_LADDER_DAYS` at 30 days or less: 30 days is a warning, 15, 7 and 1 day are critical. Each step fires once and all clear when the item is renewed. The 90 and 60 day steps are not alerts (they show on Licences and At risk).

*Known limits (round 14):* a custom-ladder alert can resolve on a day the credential scan fails; a worker restart can re-send alerts that were already firing (existing behaviour).

**Audit daily export.** The job `audit_export` runs daily at 00:45 UTC and writes `<SENTINEL_ARCHIVE_DIR>\audit\daily\audit-YYYY-MM-DD.jsonl.gz` (with `prev_hash`, `row_hash`, `hashed_at`) atomically via `.gz.part`.

**Sign-in.** Everyone, admins and managers included, can sign in with SSO or with their LDAP user name and password. Keep `SENTINEL_ADMIN_REQUIRES_SSO` off (the default; agreed 20 Dec). Only if that is ever changed: with `SENTINEL_ADMIN_REQUIRES_SSO=true`, admins and managers cannot sign in with a password (403, audited as `sso_required`); viewers and operators still can. If SSO is not set up, startup reports it as a problem, so admins are not locked out silently.

**Recovery check after a fix.** The job `verify_fix_runs` (every minute) checks fix actions that have `verify:` in the app YAML. "Did not recover" or "could not be checked" e-mails `SENTINEL_MANAGER_EMAILS` and is in the audit log as `fix_action.verify`.

**SENTINEL's own service levels** are on Platform health: API availability (30 days), slowest API route, expected signals with data, time since the alert rules last ran, fresh backups, audit hash chain, and the series difference between the two VictoriaMetrics copies. Log ingest delay and alert e-mail delay are shown as "not measured". Set targets with `SENTINEL_SELF_SLO_TARGETS`, for example `{"api_availability": 99.9, "api_p95_ms": 1500, "alert_eval_lag_s": 180, "vm_copy_gap_pct": 5}`; without a target a row shows "Target not set".

**Stale and Unreachable.** A red component that shows **Stale** sent data before but nothing in the last few minutes (up to a day back): look at its collector or poller. **Unreachable** means SENTINEL could not connect to the URL at all (DNS, refused, timeout or TLS): check the address, firewall path and certificate from the SENTINEL VM. **No data** means nothing ever arrived. All three count as downtime in SLOs and reports, the same as Critical.

## 7. On-call and escalation
- **Rota:** on **Alerts & On-Call**, download the template, fill one row per day (Date, Region, Primary, Secondary, Manager) and upload it with **Upload rota** (managers and admins). Uploading again replaces the rows for the same dates and region. Region must match `SENTINEL_ONCALL_REGION`.
- **Acknowledge:** operators click **Acknowledge** on an alert to take it. Acknowledged alerts are never escalated.
- **Escalation:** the worker job `escalate_alerts` runs every minute. A critical alert that is open, not acknowledged and not in maintenance for `SENTINEL_ESCALATION_AFTER_MIN` minutes (default 15) is e-mailed once to today's secondary, or to `SENTINEL_ESCALATION_EMAIL` when the rota has no row for today. SMTP must be configured.

## 8. Fix-action run limit
A fix can run at most 3 times per component per hour. When the limit is hit, the Run button shows the error and an admin sees **Reset run limit** next to it. The reset is written to the audit log, and runs before it stop counting.

## 9. SENTINEL's own API metrics
Each API node writes `sentinel_api_requests_total`, `sentinel_api_errors_total` and `sentinel_api_request_duration_ms` to VictoriaMetrics every minute, labelled by route and `instance` (the VM name). Turn it off with `SENTINEL_API_METRICS_PUSH=false`.

**API limits.** Each signed-in user may make `SENTINEL_API_RATE_INTERACTIVE_PER_S` (20) calls a second, and `SENTINEL_API_RATE_HEAVY_PER_S` (2) a second to log search, facets, volume, patterns, log query, Excel upload and report preview, each divided by `SENTINEL_API_WORKERS`, with a 5 second burst. Over the limit the answer is 429 with `Retry-After`. Metric ranges are limited to `SENTINEL_API_MAX_RANGE_DAYS` (90); a log search longer than 24 hours needs an app, component, host or level. Every error answer carries `request_id`, the same value as the `X-Request-ID` header and the API log line.

**Short answer cache.** Busy read pages (estate, map, inbox, problems and others) keep their answer for 10 to 30 seconds per app, environment, page, filters and role. After a successful change (ack, verdict, approval, fix run, maintenance window, subscription, renewal) the API clears the related pages at once, so the next read shows the change. The cache lives in each API process: with `SENTINEL_API_WORKERS` above 1, a page served by another process can be up to its cache time old. A restart clears it. The app map and estate graph are cached 15 seconds, also for a past time (`at=`).

**Log search words.** One plain word (letters and digits only, for example `OutOfMemoryError`) finds that whole word, and ClickHouse skips the blocks that cannot hold it, so it is fast on big ranges. It does not find the word inside a longer word (`error` does not find `errors`). Several words, or text with `-`, `_` or `.` (for example `jenkins-oc1`), find the text anywhere. Put text in double quotes (`"err"`) to find it inside longer words. The level filter uses the OpenTelemetry severity number, and falls back to the level text for senders that do not set it. The four facet lists load at the same time; if one is slow (over 10 s) the others still show and the page says the result may be incomplete.

**Log table additions.** After `infra/pre-req/03-clickhouse-rhel/sql/apply-otel-logs-additions.sh` has run on ch1 and `SENTINEL_LOGS_STORED_COLUMNS=true`, app/component/host filters use plain indexed columns and the Logs volume chart reads whole minutes from the 1-minute rollup (same numbers as before, checked). If the additions are missing or dropped, the API falls back to the old way by itself within 10 minutes and Data readiness → Logs says `not_configured`. Steps, checks and roll back: the 03-clickhouse-rhel README, "Log table additions".

**Server page.** CPU, memory, disks, network and recent logs are fetched at the same time; if one store call fails, only that panel is empty. Disks leave out pseudo and read-only file systems (tmpfs, squashfs, ISO and overlay mounts, read-only mounts), like health rules and Capacity, because they always show 100 % full. Metric names were checked against the real collector (otelcol-contrib 0.160 → VictoriaMetrics: `system_cpu_utilization_ratio`, `system_memory_utilization_ratio`, `system_filesystem_utilization_ratio`, `system_network_io_bytes_total`); queries also accept the names without the unit suffix. Health, Capacity and At risk read the per-minute rollup series `cpu_used_pct`, `mem_used_pct` and `disk_used_pct` that the worker writes from these.

**Times on screen** are in `SENTINEL_UI_TIME_ZONE` (default `Asia/Kolkata`, shown as IST); hover a time to see UTC. Exports and the API stay UTC. The Home "Agents online" tile turns amber below `SENTINEL_UI_AGENTS_WARN_PCT` (95) and red below `SENTINEL_UI_AGENTS_CRIT_PCT` (90).

**Logs live tail** asks only for lines newer than the newest line on screen, uses the same app, component, host and level filters as the search, never looks back more than 5 minutes, pauses while the browser tab is hidden and keeps at most 1000 lines on screen.

## 10. Demo data (`stg_demo`)
The `stg_demo` environment is an isolated sample-data validation environment for non-production (`staging` / `dev`). Startup refuses `SENTINEL_DEMO_ENV=true` when `SENTINEL_ENVIRONMENT=prod`.

- **Enable / seed:**
  1. Set `SENTINEL_DEMO_ENV=true` in the environment file and restart `sentinel-api` and `sentinel-worker`.
  2. Seed PostgreSQL and backfill VictoriaMetrics:
     ```powershell
     ..\venv\Scripts\python.exe -m sentinel.cli demo seed --reset
     ```
- **Disable / purge:**
  1. Set `SENTINEL_DEMO_ENV=false` and restart `sentinel-api` and `sentinel-worker` (`stg_demo` immediately disappears from the UI and API).
  2. Delete demo rows from PostgreSQL (and optionally delete `sentinel_env="stg_demo"` series from VictoriaMetrics):
     ```powershell
     ..\venv\Scripts\python.exe -m sentinel.cli demo purge --metrics
     ```



## S3 Binary Store Check (Manual Verification)

If `art-s3-unreachable` or `art-s3-slow` fires, verify reachability and read-only credentials from an admin workstation:

```powershell
aws --endpoint-url $env:SENTINEL_S3_ENDPOINT_URL s3api head-bucket --bucket $env:SENTINEL_S3_BUCKET
aws --endpoint-url $env:SENTINEL_S3_ENDPOINT_URL s3api list-objects-v2 --bucket $env:SENTINEL_S3_BUCKET --max-items 1
```

## Removing Demo Data & the UI `DEMO` Button

Once STG/PROD is live and validated, run `scripts/remove-demo.py` from `SENTINEL-Personal/` to disable demo mode, hide the `DEMO` (`stg_demo`) button in the UI, and back up + remove `fixtures/*demo*`:

```powershell
# 1. Preview changes (dry-run, changes nothing)
backend\.venv\Scripts\python.exe scripts\remove-demo.py

# 2. Apply cleanup (sets SENTINEL_DEMO_ENV=false, hides UI DEMO button, backs up & deletes fixtures/*demo*)
backend\.venv\Scripts\python.exe scripts\remove-demo.py --apply

# 3. Rebuild frontend and restart API/worker services
cd frontend; npm run build

# 4. (Optional) List every remaining reference before deleting backend/sentinel/demo/
backend\.venv\Scripts\python.exe scripts\remove-demo.py --check
```

> **Note:** Backups are written to `backups/demo-backup-<timestamp>/` unless `--no-backup` is passed. `--delete-demo-package` refuses to delete `backend/sentinel/demo/` while any backend file still imports `sentinel.demo`.
