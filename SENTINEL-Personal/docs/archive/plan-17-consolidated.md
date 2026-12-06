# Plan 17: Consolidated Deep Analysis, Anomaly Engine, God's View & Control Plane

Written 2026-12-05 for Praveen, Claude, and Antigravity. Consolidates **Plan 15** (`docs/plan-15-deep-analysis.md`) and **Plan 16** (`docs/plan-16-control-plane-and-closing-gaps.md`) into one non-overlapping execution plan.

**Rules that apply throughout:**
- Never run `git`. Work only in the local folder.
- No fake data outside `sentinel/demo/` (`tests/test_no_fake_data.py` must stay green).
- Logs and AI prompts never leave the network; secrets only via `get_secret` (CyberArk CCP in prod).
- Every collector, integration, and view must be switchable (`switches.py`).
- Every new feature works in `stg_demo` first.

---

## 1. Comparison: Plan 15 vs. Plan 16

| Capability Area | Plan 15 | Plan 16 | Consolidated Resolution in Plan 17 |
|---|---|---|---|
| **Anomaly engine (logs, slowness, resource creep)** | Full spec (`signals.py`, `anomaly.yaml`, `detectors.py`, `0024_anomalies.py`, `AlertEngine.sync_detected`, ClickHouse `counts()`, `runway_risks`, `slo_burn`) | High-level summary | **Use Plan 15 spec verbatim** (Steps 1–2) |
| **Deep component analysis (processes, JVM, PG top queries, profiler, internal tracing)** | Full spec (`technologies.yaml`, `process` filter, JVM agent/JMX, `pg_stat_statements` + `0025`, `profile` action, `/api/platform/series`) | Mentions SQL profiler | **Use Plan 15 spec verbatim** (Step 3) |
| **Root cause, "What changed?", verdict feedback, Anomalies view** | Full spec (`rootcause.py`, `/explain`, `/verdict`, `AnomaliesView`, `Abnormal now`) | Change before-vs-after diff (`/api/changes/{id}/impact`) | **Use Plan 15 Step 4 + add Plan 16 Change Impact Diff** (Step 4) |
| **OpenSearch-level log analytics** | Full spec (`sentinel/logs/query.py` AST, `log_fields`, `saved_searches`, charts, log alerts, live tail, context, Patterns tab, log↔trace) | Logs-to-metrics rules + histogram/facets | **Use Plan 15 Step 5 + add Logs-to-Metrics rules** (Step 5) |
| **God's view & entity pages** | `Estate map` on Home, `Problem card`, `EntityPage.tsx`, `action-templates.yaml`, `?` search | Global context bar, brush-sync timeline, live edge-weighted topology + node drawer | **Use Plan 15 Step 6 + merge Plan 16 UX upgrades** (Step 6) |
| **Notebooks (O14)** | Skipped in O14 (*"evidence packs tell the story"*) | `/investigate` brush-sync workspace | **Adapt:** instead of a separate `/investigate` notebook, add brush-synchronized time selection across charts in `AnomaliesView` & `EntityPage` (keeps nav lean) |
| **Runbooks & Fleet control** | Single-step `action-templates.yaml` | Diagnostic-first multi-step runbooks + remote `otelcol` config/canary wave rollout | **Extend `action-templates.yaml`** with optional `steps:` (`diagnostic -> remediate -> verify`) + add `otelcol` canary rollout (Step 7) |
| **Alert backtest & flap suppression** | Not covered | `POST /api/alerts/rules/backtest` (7d preview) + `min_state_duration_s` | **Add in Step 7** |
| **K8s events, east-west network, reachability CVEs** | `host.net_errors` only; D20 Runtime AppSec skipped | K8s `OOMKilled`/`Evicted`/`cfs_throttled`, DNS/TCP retransmit probes, reachability tag on existing `CveFindingRow` | **Add K8s/network depth + lightweight `reachable` tag** on existing `api/security.py` without building full RASP (Step 8) |
| **Collaboration (Auto-PIR & ChatOps)** | Not covered | `GET /api/problems/{id}/pir` Markdown export + Slack/Teams interactive webhook | **Add in Step 8** |
| **`architecture.md` known gaps** | Not covered | SSO (OIDC / header), Versions donut charts, wiki rota sync, `architecture.md` doc fixes | **Add in Step 9** |

---

## 2. Builder / Reviewer Split (Antigravity & Claude)

- **Antigravity (Builder):** Implements each Step's backend models, migrations, jobs, API endpoints, frontend views/components, `stg_demo` seeders, and unit/Playwright tests; runs `pytest`, `tsc -b`, `vitest`, `eslint`, and `playwright test` after each Step.
- **Claude (Reviewer & Architecture Guardian):** Reviews each Step's diff against Plan 17 acceptance criteria, checks ClickHouse SQL parameterization, CyberArk secret handling, PROD/STG/`stg_demo` isolation, and updates `docs/architecture.md` / `docs/validation-test-plan.md` alignment.

---

## 3. Consolidated Execution Steps

### Step 1: Anomaly Foundation (from Plan 15 — A1 to A4)
1. **Signal catalogue (`backend/sentinel/predict/signals.py`):** `SignalSpec` and `catalogue(inv, cfg, switches)` covering `pack.*`, `host.*` (`cpu`, `mem`, `disk`, `disk_busy`, `net_errors`), `url.*`, `avi.*`, `journey.step_time`, `service.p95`, `db.mean_query_ms`, `process.rss`, `jvm.*`, `logs.*`. Add collector switches `anomaly_slowness`, `anomaly_resource`, `anomaly_logs`, `anomaly_errors` to `ALL_COLLECTORS`.
2. **Config (`inventory/anomaly.yaml` + `sentinel/inventory/anomaly_config.py`):** `spike`, `cold_start`, `creep`, `silence`, `agreement`, `families`, `overrides`. Add to `inventory-example/` and `inventory-demo/`.
3. **Detectors (`backend/sentinel/predict/detectors.py`):** Pure functions `spike`, `cold_start`, `creep` (Theil-Sen slope), `shift`, `silence`, `agreement`.
4. **Storage, jobs & alerts:**
   - **Migration `0024_anomalies.py`:** `anomalies` table (`AnomalyRow`), `BaselineRow.entity`, `LogPatternRow.component`. Retention: 90 days (closed rows).
   - **Jobs (`predict_jobs.py`):** `_baselines` (per entity), `_anomalies` (every 300s, `sentinel_anomaly_score` only for open anomalies), `anomaly_creep` (every 3600s), `_change_points` -> `shift`.
   - **Alerts (`alerts/engine.py`):** `AlertEngine.sync_detected(source, items, now)` reusing `_fire`/resolve, maintenance windows, and switches. Rule id `anomaly/<family>/<signal>`; `medium+` alerts by default.

### Step 2: Log Anomalies, Runway & SLO Burn (from Plan 15 — A4b to A6)
1. **ClickHouse `counts()` (`stores/logs.py` + `DemoLogStore`):** `SELECT toStartOfInterval(...) ... count(), countIf(SeverityNumber >= 17) GROUP BY` (`app`, `component`, `host`).
2. **Job `log_anomalies` (every 300s):** Signals `logs.errors`, `logs.error_ratio`, `logs.volume` (`silence` suppressed when host agent is down).
3. **`_log_patterns` upgrade:** Mine per `app/component`; flag `new_exception` (`confidence: medium`); store 3 redacted sample lines in `explain.samples`.
4. **Resource runway (`correlate/risks.py`):** Read open `creep` anomalies with `limit`, classify `act` (< 3d) and `watch` (3–14d).
5. **SLO burn job (`slo_burn`, every 300s):** Use `sentinel/slo.py` `burn()` for 1h+6h fast/slow burn (`14.4` critical, `6.0` warning) via `sync_detected(source="slo")`.

### Step 3: Deep Component Data & Cardinality Budget (from Plan 15 — B1 to B5, E1)
1. **Processes & technology (`inventory/technologies.yaml`, `discover/technology.py`, `GET /api/hosts/{host}/processes`):** Add `otelcol` `filter/process_top` + `transform` (drop `process.pid` / `command_line`), validate with `otelcol validate`, add Host **Processes** tab and Inventory `undeclared_technology` drift.
2. **Cardinality budget (`E1`):** `GET /api/platform/series` querying VictoriaMetrics `/api/v1/status/tsdb` against `SENTINEL_SERIES_BUDGET` (warn at 80%) + readiness check `series_budget`.
3. **Database top queries (`B3`):** `db_queries` job (`pg_stat_statements` deltas via `sentinel_ro`), **Migration `0025_db_queries_and_saved_searches.py`** (`db_query_stats` + `saved_searches`), `db_query_mean_ms` top-10 metric, `GET /api/databases/{id}/queries`, Databases **Top queries** tab.
4. **JVM metrics (`B2`):** `AppFile.jvm` (`agent` or `jmx`), `render-tracing --metrics-only`, `jvm.*` signals, App **JVM** tab.
5. **On-demand profiling (`B4`) & internal tracing helper (`B5`):** `FixAction` `type: "profile"` (async-profiler via SSH/WinRM, stored as evidence), `render-tracing --all-java-on-host` (internal apps only).

### Step 4: Root Cause, Explain, Feedback, Change Diff & Anomalies View (Plan 15 A7–A10 + Plan 16 B4)
1. **Anomaly-timing root cause (`sentinel/correlate/rootcause.py`):** `rank(start_node, dep_map, anomalies, changes, window)` walking depth 4, scoring earliest anomaly + peak + agreeing signals + change weight; feed top 3 into `correlate/engine.py` (`source="anomaly_timing"`).
2. **"What changed?" (`GET /api/anomalies/{id}/explain`):** Cached 10m in `AnomalyRow.explain` (top 5 log templates, slowest URLs/DB queries, top process deltas, 24h changes, ranked causes, optional internal AI summary).
3. **Change before-vs-after diff (Plan 16 `B4`):** `GET /api/changes/{id}/impact` comparing `[at - 60m, at]` vs `[at, at + 60m]` (error rate, P95, CPU/mem delta, newly appearing log templates) rendered in `ChangesView.tsx` and Problem detail.
4. **Verdict feedback (`POST /api/anomalies/{id}/verdict`):** 3 `not_anomaly` verdicts in 7d raise signal `z` by `+0.5` (cap `+2.0`) in `anomaly_tuning` settings.
5. **Anomalies view & Home tile:** `GET /api/anomalies`, `views/anomalies/` (3 swim-lanes: Logs, Slowness, Resource + table + explain/verdict drawer), Home **Abnormal now** tile.

### Step 5: OpenSearch-Level Log Analytics & Logs-to-Metrics (Plan 15 C1–C9 + Plan 16 D1)
1. **SENTINEL Query Language (`sentinel/logs/query.py`):** Hand-written recursive-descent AST -> parameterized ClickHouse SQL (and Python evaluator for `DemoLogStore`), `POST /api/logs/query`.
2. **Saved searches (`C3`):** `GET/POST/PUT/DELETE /api/logs/saved` (table in migration `0025`), sidebar + `Ctrl+K` integration + `/logs?saved=<id>`.
3. **Patterns tab (`C8`), Surrounding lines (`C7`), Live tail (`C6`):** `/api/logs/patterns`, `/api/logs/context`, `/api/logs/tail` (2s poll, 15m / tab-hidden stop).
4. **Field extraction (`C2`), Charts & field panel (`C4`), Log alerts (`C5`), Log↔Trace links (`C9`):** `AppFile.log_fields` + `sentinel logs materialize`, `log_query` dashboard panel, ClickHouse count-based log alerts + YAML rule draft button, `TraceId` bloom index + `/traces/<id>` links.
5. **Logs-to-Metrics extraction rules (Plan 16 `D1`):** `LogMetricRule` emitting `sentinel_log_rule_matches_total{app, rule}` every minute so long-term trends avoid scanning raw logs.

### Step 6: God's View, Global Context & Live Topology (Plan 15 D1–D5 + Plan 16 B1–B3)
1. **Persistent global context bar (Plan 16 `B1`):** Extend `EnvContext` to `ScopeContext` (`env`, `region`, `app`, `host`, `timeRange`) synced with URL params across all views, with a header "Clear scope" pill.
2. **Estate map & Live edge-weighted topology (Plan 15 `D1` + Plan 16 `B3`):** `GET /api/estate/map` + live edge overlays (`rps`, `error_pct`, `p95_ms`) on `Topology`; clicking any node opens a slide-over drawer (Golden Signals, recent error logs, recent changes, blast radius, link to EntityPage).
3. **Problem card (`D2`) & Unified `EntityPage.tsx` (`D3`):** Overview (with baseline bands + brush-sync time selection across charts), Anomalies, Logs, Traces, Processes, JVM, Top queries, Changes, Incidents, Versions, Actions, Dependencies; add `/entity/avi/<id>` and `/entity/nas/<id>`.
4. **One search box (`D5`):** Header Find asset `?query` opens `/logs?q=<query>`.

### Step 7: Control Plane — Runbooks, Canary Fleet Rollout & Alert Backtest (Plan 15 D4 + Plan 16 C1–C2, C4)
1. **Action templates & diagnostic-first multi-step runbooks (`D4` + `C1`):** `inventory/action-templates.yaml` supporting single actions and optional multi-step `steps:` (`diagnostic` -> `remediate` -> `verify`), storing diagnostic output as an `ActionRunRow` artifact under existing 4-eyes approvals and 3/hr breaker.
2. **Remote `otelcol` validation & canary wave rollout (`C2`):** `POST /api/collectors/config/validate` and `POST /api/collectors/rollout` using `deploy_waves.py` with automatic pause/rollback if agent uptime drops.
3. **Alert 7-day backtest & flap suppression (`C4`):** `POST /api/alerts/rules/backtest` + `min_state_duration_s` in `alerts/engine.py` + "Preview over 7d" button in UI.

### Step 8: K8s/Network Depth, Reachability CVEs & Collaboration (Plan 16 D2–D4)
1. **K8s events & east-west network (`D2`):** Ingest K8s warning events (`OOMKilled`, `Evicted`, `CrashLoopBackOff`, `cfs_throttled_periods_total`) and `probe/` DNS latency (`sentinel_probe_dns_ms`) + TCP retransmits.
2. **Reachability-ranked CVEs (`D3`):** Enrich `GET /api/security` with `reachable: bool` and `exposure` (`vip | internal | dormant`) using Step 3's discovered processes and Avi VIPs.
3. **Auto-PIR & Bidirectional ChatOps (`D4`):** `GET /api/problems/{id}/pir` Markdown export + signed Slack/Teams webhook (`sentinel/notify/chatops.py`) for Acknowledge / Open Logs / Request Fix.

### Step 9: Closing `architecture.md` Gaps (Plan 16 A1–A4)
1. **SSO Sign-In (`A1`):** `sentinel/auth/sso.py` (OIDC PKCE + trusted header mode, `Settings.auth_mode`) + `LoginPage.tsx` SSO button.
2. **Versions Donut Charts (`A2`):** SVG compliance & OS distribution donuts on `VersionsView.tsx`.
3. **Wiki / SharePoint Rota Sync (`A3`):** `sentinel/oncall/wiki_sync.py` + `sync_oncall_rota` job + dry-run preview in `AlertsView.tsx`.
4. **Docs alignment (`A4`):** Update `docs/architecture.md`, `docs/inventory.md`, `docs/go-live-checklist.md`, and `docs/validation-test-plan.md` (Part 9).

---

## 4. Database Migrations, `stg_demo`, and Verification

- **Migrations:**
  - `0024_anomalies.py` (`anomalies`, `baselines.entity`, `log_patterns.component`)
  - `0025_db_queries_and_saved_searches.py` (`db_query_stats`, `saved_searches`)
  - `0026_runbook_artifacts_and_log_rules.py` (if persistent log-to-metric rules or runbook artifact refs need DB storage)
- **`stg_demo` (`sentinel/demo/`):** Add `analysis_seed.py` (`seed_analysis` / `purge_analysis`) plus demo metrics/logs/traces for creeping disk, slow DB top query, Jenkins log surge + new exception, silence case, `not_anomaly` verdict, multi-step runbook artifact, K8s `OOMKilled`, reachable vs. dormant CVEs, and `DEMO-CHG-001` before/after diff.
- **Verification Gates (after every Step):**
  - Backend: `.venv\Scripts\pytest.exe -q` (including `tests/test_no_fake_data.py`, `tests/demo/`, `tests/perf/` scale test for 1,950 hosts `< 60s`, and `alembic check` on PG16).
  - Frontend: `npx tsc -b`, `npx vitest run`, `npx eslint .`.
  - Playwright E2E: `e2e/perf.spec.ts`, `e2e/demo.spec.ts`, and new E2E flows (spike -> Anomalies -> explain -> verdict; log query -> save -> alert draft; Home map -> EntityPage -> runbook; Change diff & PIR export).
