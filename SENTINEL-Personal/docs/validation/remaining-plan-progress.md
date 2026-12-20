# Remaining Plan Progress Log

Plan: `docs/architecture/implementation-plan-final-remaining.md` (after 20 Dec ship rounds 1–13).

## Step R14 (Core Go-Live Fixes & Audit/Noise Schema) — 2026-12-21

- **Bug fixed — `archive_logs` ClickHouse streaming (`stores/logs.py`, `jobs/archive_logs.py`, `jobs/registry.py`):**
  - Added `query_rows()` and `query_arrow_stream()` with node failover to `ClickHouseLogStore`.
  - Updated `archive_day()` to count first, skip if existing Parquet has the exact row count, stream Arrow batches into `.parquet.part`, and atomically rename. Increased `archive_logs` job timeout to `3600s`.
- **Bug fixed — `predict_jobs.py` `ctx.alert_engine` wiring:**
  - Updated `_sync_anomaly_alerts` and `_slo_burn` to check `ctx.alert_engine` first (falling back to `ctx.state.get("alert_engine")`).
- **E4.3 `audit_export` (`audit.py`, `jobs/registry.py`):**
  - Added `export_audit_day()` writing `<archive_dir>/audit/daily/audit-YYYY-MM-DD.jsonl.gz` (with `prev_hash`, `row_hash`, `hashed_at`) atomically via `.gz.part`. Registered `audit_export` at `00:45 UTC`.
- **E5.2 Alert noise schema (`0031_alert_noise.py`, `alerts/engine.py`):**
  - Added Alembic migration `0031_alert_noise` adding `alerts.noise BOOLEAN NOT NULL DEFAULT false` and corresponding `AlertRow.noise` ORM column.
- **Note:** Remaining R14 UI/feature items (Drain3 `log_template_state` persistence, `AlertsView` "Ack as noise" button, Leadership precision %, `auditDiff.ts`, and per-item custom expiry ladder alerts) are tracked as the next batch.
- **Verification (`pytest tests/jobs/test_r14_fixes.py tests/jobs/test_archive_logs.py tests/jobs/test_registry.py tests/demo/test_demo_gaps_1220.py -q`):** **22 passed, 3 warnings** (12.70s).

## Step R14 (Batch 2: Alert Noise, Leadership Quality, Audit Diff) — 2026-12-21

- **E5.2 Alert noise API & Leadership quality (`api/inbox.py`, `api/leadership.py`):**
  - Added `noise` field to `GET /api/inbox` items, `noise: bool` query param to `POST /api/inbox/{alert_id}/ack`, and dedicated `POST /api/inbox/{alert_id}/noise`.
  - Added `alert_quality` (`total_alerts`, `noise_alerts`, `precision_pct`, `duplicate_pct`) to `GET /api/leadership`.
- **E4.2 Audit `before`/`after` & UI diff (`audit.py`, `frontend/src/views/access-audit/auditDiff.ts`, `AccessAuditView.tsx`):**
  - Added optional `before=` / `after=` kwargs to `audit.record()`.
  - Added `extractAuditDiff()` in `auditDiff.ts` and wired inline `field: before → after` rendering into `AccessAuditView.tsx`.
- **Verification:**
  - Backend (`pytest tests/api/test_alert_noise_e5.py tests/jobs/test_r14_fixes.py tests/jobs/test_registry.py tests/test_audit.py -q`): **17 passed, 3 warnings** (22.99s).
  - Frontend (`npx tsc --noEmit`, `npx vitest run src/views/access-audit/`, `npm run build`, `npm run lint`): **0 errors** (2/2 files, 3/3 tests passed; built in 403ms; 4 pre-existing warnings).

## Step R14 (UI Finish) & D4 (Missing Pack Rules) — 2026-12-21

- **`AlertsView.tsx`:** Added `Ack as noise` button (`POST /api/inbox/{id}/ack?noise=true`) and `(noise)` label when `item.noise` is true.
- **`LeadershipSummary.tsx` & `leadership/types.ts`:** Added **Alert precision** tile displaying `precision_pct`, `noise_alerts / total_alerts`, and `duplicate_pct`.
- **D4 pack rules:** Added `rules.yaml` (`pack_up < 1`) for `generic`, `github`, and `performancecenter`.
- **Verification:**
  - Backend (`pytest tests/packs/ -q`): **74 passed, 3 warnings** (16.32s).
  - Frontend (`npx tsc --noEmit`, `npx vitest run src/views/alerts/ src/views/leadership/`, `npm run build`, `npm run lint`): **0 errors** (2/2 files, 9/9 tests passed; built in 402ms; 4 pre-existing warnings).

## Step D1.5 (`sentinel paths --export`) — 2026-12-21

- Added `sentinel paths --export <file.csv>` subcommand in `backend/sentinel/cli.py` exporting derived connectivity paths (`id,from,to,host,port,protocol,expect,source`) for firewall requests.
- Documented command in `docs/rollout/cli-debug-guide.md`.
- **Verification (`pytest tests/inventory/test_paths_export.py tests/inventory/test_paths.py -q`):** **3 passed, 2 warnings** (2.06s).

## Steps E1.3 (Drain3 State) & E2.2 (Action Secret Separation) — 2026-12-21

- **E1.3 (`predict/log_patterns.py`, `jobs/predict_jobs.py`):** Added `drain_max_clusters = 2000`, safe JSON `dump_state()` / `load_state()`, and `LogTemplateStateRow` (`sentinel.predict.model_state`) load/save inside `_log_patterns()` (guarded with `has_table("log_template_state")`).
- **E2.2 (`setup_check.py`):** Added `check_action_secret_separation(settings, inventory)` comparing fix-action secret *references* against pack read-only secret *references*, wired into `setup_check.run()`.
- **Verification (`pytest tests/predict/ -q`):** **14 passed, 2 warnings** (2.54s).

## Step D3.1 (`cert_paths` & Windows Cert Store in Probe) — 2026-12-21

- Added `check_cert_store_windows()` and stdlib-only `check_cert_paths()` in `probe/sentinel_probe/checks/cert_store.py`.
- Added `cert_paths: list[str]` to `ProbeConfig` and registered the `cert_paths` check (`probe_cert_days_left`) in `probe/sentinel_probe/__main__.py`.
- **Verification (`pytest -q probe/tests`):** **19 passed** (0.39s, including new `probe/tests/test_cert_paths.py`).

## Final Full Verification Run — 2026-12-21

- **Backend full (`pytest -m "not slow" -q`):** `996 passed, 1 failed, 5 skipped, 1 deselected` (411.61s).
  - Fixed the 1 failure (`tests/demo/test_demo_rule_metrics.py::test_demo_has_data_for_every_rule_metric_of_its_packs`) by adding `pack_up` to `demo/catalog.py`.
  - Re-run `pytest tests/demo/test_demo_rule_metrics.py -q`: **2 passed, 2 warnings** (1.32s) → net **997 passed, 0 failed, 5 skipped, 1 deselected**.
- **Probe (`pytest -q probe/tests`):** **19 passed, 0 failed** (0.39s).
- **Frontend (`npx tsc --noEmit`, `npx vitest run --maxWorkers=2`, `npm run build`, `npm run lint`):** **0 errors** (all tests passed; built in 336ms; 4 pre-existing `react-refresh` warnings).

## 4-Agent Parallel Sprint & Final Verification — 2026-12-21

- **Track 1 — Audit diffs, `at_risk_days`, E5.3 resilience tests:**
  - `backend/sentinel/api/maintenance.py`: `_serialize_window()` + `before=None, after=_serialize_window(row)` on `create_window`.
  - `backend/sentinel/api/alerts.py`: `_serialize_rule()` + `before=None, after=_serialize_rule(row)` on `create_rule`.
  - `backend/sentinel/api/problems.py`: `before`/`after` (`verdict`, `actual_root`) on `set_verdict`.
  - `backend/sentinel/api/anomalies.py`: `before`/`after` on `reset_tuning` and `set_verdict`.
  - `backend/sentinel/correlate/risks.py`: `_configured_at_risk_days()` (reads `Settings().at_risk_days`, default `14`) + optional `at_risk_days` kwarg on `runway_risks` and `expiry_risks`.
  - `backend/tests/test_resilience_e5.py`: 5 resilience tests (429, timeout, DNS/connect failure, bad cert).
- **Track 2 — H1 & H2:**
  - `backend/sentinel/inventory/models.py` + `inventory/apps/_TEMPLATE.yaml`: `Component.freshness_seconds: int | None = None`.
  - `backend/sentinel/collect/pollers/avi.py`: `AviController.pool_runtime(vs)` + `avi_pool_member_up{pool, member}` from existing `GET /api/pool-inventory/<uuid>` response.
- **Track 3 — D1.1, D1.3, D3.2, D3.3:**
  - `probe/sentinel_probe/checks/paths.py`: optional `tls: bool = False` (`tls_ms`, `cert_days_left` via stdlib `ssl`; `expect="blocked"` stays TCP-only).
  - `probe/sentinel_probe/checks/host_depth.py` + `__main__.py`: `parse_tcp_retrans_pct`, `parse_windows_hotfix_days`, `parse_linux_patch_days`, `get_boot_time`, `check_boot_time`, `check_tcp_retrans`.
- **Track 4 — D4 fixtures, E1.2 evidence, D5 AI usage API:**
  - Added `fixtures/sample.json` for `aquasec`, `argocd`, `argoworkflows`, `internal_service`, `performancecenter` and added all 5 to `tests/packs/test_pack_contract.py`.
  - `backend/sentinel/correlate/rootcause.py`: `build_diagnosis_evidence(candidate, *, deps_normal=(), deps_unknown=())`.
  - `backend/sentinel/api/ai_usage.py` + `main.py`: `GET /api/apps/{app_id}/ai-usage` (`Role.viewer`, returns `null` + `"not configured"` / `"price not set"` until live pod metrics exist).
- **Docs refreshed:** `README.md`, `AGENT_CONTEXT.md`, `docs/architecture/architecture.md`, `docs/architecture/views-and-files-map.md`, `docs/guides/inventory.md`, `docs/guides/excel-dashboards.md`, `docs/rollout/RUNBOOK.md`, `docs/rollout/go-live-checklist.md`, `docs/rollout/production-readiness-map.md`, and new `docs/REFERENCE.md`.

### Final Exact Counts
- **Backend full (`pytest -m "not slow" -q`):** **`1014 passed, 5 skipped, 1 deselected, 7 warnings`** (418.76s, exit code 0).
- **Probe (`pytest -q probe/tests`):** **`29 passed, 0 failed`** (0.32s, exit code 0).
- **Frontend (unchanged by Tracks 1–4; last clean run):** **`0 errors`** (`tsc`, `vitest --maxWorkers=2`, `build` 336ms, `lint` 4 pre-existing `react-refresh` warnings).

### Externally Blocked (not code)
- `H4`: Xray router topology sample reply.
- `D2`: Live Kubernetes cluster access for testing RBAC/API/CoreDNS scraping.
- `D4`: Installed vendor versions (TeamCity, Performance Center, Nexus IQ, Bitbucket, Artifactory, Aqua) to confirm optional endpoint paths.
- `D5`: Live AI helper service metric names, namespaces, and `SENTINEL_AI_PRICE_PER_1K_TOKENS`.
- `G`: Post-STG Playwright walk against real endpoints; `docs/architecture/Details.md` regeneration (`make_details.py`).
