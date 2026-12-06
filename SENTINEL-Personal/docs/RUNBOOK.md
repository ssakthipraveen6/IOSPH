# SENTINEL Production Operations Runbook

## 1. Service Management (Windows)
- `sentinel-api` — HTTPS FastAPI + React UI on `:8443` behind Avi VIP
- `sentinel-worker` — Background polling, alerting, correlation, and ITSM sync
- `victoriametrics` — Time-series store on `:8428` (TLS + bearer/basic auth)

```powershell
Get-Service sentinel-api, sentinel-worker, victoriametrics
Restart-Service sentinel-api
```

## 2. Health & Pre-flight Checks
```powershell
cd "C:\Program Files\SENTINEL\current\backend"
..\venv\Scripts\python.exe -m sentinel.cli doctor
..\venv\Scripts\python.exe -m sentinel.cli smoke --url https://sentinel.corp.local
```
- `/livez` — Process liveness (200 OK)
- `/readyz` — PostgreSQL + VictoriaMetrics readiness (200 OK or 503)

## 3. Logs
Structured JSON logs are written to `SENTINEL_LOG_DIR` (`sentinel-api.log`, `sentinel-worker.log`), rotated at 50 MB x 10 files, with `request_id` correlation (`X-Request-ID` header).

## 4. Upgrade & Rollback
```powershell
.\pre-req\01-windows-services\upgrade.ps1 -EnvFile C:\ProgramData\SENTINEL\sentinel.env
# If smoke check fails:
.\pre-req\01-windows-services\upgrade.ps1 -Rollback
```

`upgrade.ps1` and `install.ps1` run the database migrations (`alembic upgrade head`). If you copy files by hand instead, run it yourself before starting the services:
```powershell
cd "C:\Program Files\SENTINEL\current\backend"
..\venv\Scripts\python.exe -m alembic upgrade head
```

## 5. Data retention
The worker job `purge_history` runs every day at 01:30 UTC:
- It deletes closed problems, ended alerts, changes, finished requests, fix runs, ended maintenance windows, host file changes and closed CVE findings that are older than `SENTINEL_RETENTION_DAYS` (default 180).
- It deletes audit events older than `SENTINEL_AUDIT_RETENTION_DAYS` (default 365). Before deleting them, it copies them to `<SENTINEL_ARCHIVE_DIR>\audit\audit-<date>.jsonl.gz`. If the NAS can't be reached, nothing is deleted and the job tries again the next night.
- It never deletes open items.

The job `stuck_runs` runs every 5 minutes. It marks a fix run as failed when the run has shown "running" for more than 2 hours, which happens when the API restarted during the run.

## 6. Background jobs
**Platform health** lists each job with its state, how long its last run took, and how often it was skipped because the previous run was still going. If a job is skipped again and again, it is hanging. The usual cause is a slow outside system, such as ServiceNow, Jenkins or the NAS.

## 7. On-call and escalation
- **Rota:** on **Alerts & On-Call**, download the template, fill one row per day (Date, Region, Primary, Secondary, Manager) and upload it with **Upload rota** (managers and admins). Uploading again replaces the rows for the same dates and region. Region must match `SENTINEL_ONCALL_REGION`.
- **Acknowledge:** operators click **Acknowledge** on an alert to take it. Acknowledged alerts are never escalated.
- **Escalation:** the worker job `escalate_alerts` runs every minute. A critical alert that is open, not acknowledged and not in maintenance for `SENTINEL_ESCALATION_AFTER_MIN` minutes (default 15) is e-mailed once to today's secondary, or to `SENTINEL_ESCALATION_EMAIL` when the rota has no row for today. SMTP must be configured.

## 8. Fix-action run limit
A fix can run at most 3 times per component per hour. When the limit is hit, the Run button shows the error and an admin sees **Reset run limit** next to it. The reset is written to the audit log, and runs before it stop counting.

## 9. SENTINEL's own API metrics
Each API node writes `sentinel_api_requests_total`, `sentinel_api_errors_total` and `sentinel_api_request_duration_ms` to VictoriaMetrics every minute, labelled by route and `instance` (the VM name). Turn it off with `SENTINEL_API_METRICS_PUSH=false`.

## 10. Demo data (`stg_demo`)
The `stg_demo` environment is an isolated sample-data validation environment for non-production (`staging` / `dev`). Startup refuses `SENTINEL_DEMO_ENV=true` when `SENTINEL_ENVIRONMENT=prod`.

- **Enable / seed:**
  1. Set `SENTINEL_DEMO_ENV=true` in the environment file and restart `sentinel-api` and `sentinel-worker`.
  2. Seed PostgreSQL and backfill VictoriaMetrics:
     ```powershell
     ..\venv\Scripts\python.exe -m sentinel.cli demo seed --backfill 7d --reset
     ```
- **Disable / purge:**
  1. Set `SENTINEL_DEMO_ENV=false` and restart `sentinel-api` and `sentinel-worker` (`stg_demo` immediately disappears from the UI and API).
  2. Delete demo rows from PostgreSQL (and optionally delete `sentinel_env="stg_demo"` series from VictoriaMetrics):
     ```powershell
     ..\venv\Scripts\python.exe -m sentinel.cli demo purge --metrics
     ```


