# Plan 16: Control Plane, Synchronized Investigation & Remaining Gaps

Written 2026-12-05 for Praveen and Antigravity. Follows Plan 15 (`docs/plan-15-deep-analysis.md`).

**Goal:** Close the remaining gaps in `docs/architecture.md` and add the high-leverage capabilities not yet covered by Plan 15 so SENTINEL-Personal operates as a complete **God's View** and **single control plane** for monitoring, correlation, and infra/app management.

**Rules that still apply:**
- Never run `git`. Work only in the local folder.
- No fake data outside `sentinel/demo/` (`tests/test_no_fake_data.py` must stay green).
- Logs and AI prompts never leave the network; secrets only via `get_secret` (CyberArk CCP in prod).
- Every collector, integration, and view must be switchable (`switches.py`).
- Every new feature works in `stg_demo` first.

---

## 1. Scope Split (Plan 15 vs. Plan 16)

Plan 15 already covers:
- **Anomaly engine v2** (signal catalogue, seasonal MAD/Z-score baselines, log template clustering, resource runway, Davis-style first-mover correlation, "What changed?").
- **Deep component analysis** (process/tech detection, JVM metrics, PostgreSQL query analysis, on-demand profiling, opt-in tracing).
- **OpenSearch-style log analytics** (query language, field extraction, saved searches, visualise, log alerts, live tail, surrounding lines, patterns tab, log-to-trace links).
- **God's view foundation** (estate health map, problem card, entity page, management actions, unified search) and **cardinality/worker budgets**.

Plan 16 covers everything remaining:
- **Part A:** `architecture.md` known gaps (SSO, Versions donut charts, wiki rota sync, doc alignment).
- **Part B:** Investigation UX & live topology upgrades (persistent global context bar, brush-synchronized notebook, live edge-weighted topology + slide-over drawer, release/change before-vs-after diff).
- **Part C:** Control plane & automation (diagnostic-first multi-step runbooks, remote `otelcol` canary wave rollout, multi-window SLO burn-rate alerts, alert 7-day backtest + flap detection).
- **Part D:** Telemetry efficiency, network/K8s depth & collaboration (ClickHouse logs-to-metrics rules, K8s events + east-west TCP/DNS health, reachability-ranked CVEs, auto-PIR export + bidirectional ChatOps).
- **Part E:** `stg_demo` data, tests, and verification.

---

## Part A: Closing `architecture.md` Gaps & Doc Alignment

### A1. SSO Sign-In (OIDC / SAML / Trusted Header)
- **Backend:** Add `sentinel/auth/sso.py` supporting OIDC authorization-code flow (PKCE) and trusted reverse-proxy header mode (behind Avi/enterprise SSO), gated by `Settings.auth_mode` (`ldap | sso | both`). Map IdP group claims to existing AD role mapping (`viewer`, `operator`, `manager`, `admin`). Keep AD/LDAP login as fallback when `auth_mode == "both"`.
- **Frontend:** Show "Sign in with SSO" button on `LoginPage.tsx` when `/api/auth/providers` reports SSO enabled.
- **Tests:** `tests/auth/test_sso.py` (claim validation, group-to-role mapping, prod config checks).

### A2. Versions Page Donut Charts
- **Frontend:** Add lightweight SVG donut charts to `VersionsView.tsx` showing:
  - Agent version compliance (`current` vs `drift` vs `silent`)
  - App target-version compliance (`on target` vs `drifted`)
  - OS distribution across inventory hosts
- **Tests:** Update `VersionsView.test.tsx` to assert donut chart rendering and counts.

### A3. Automated Rota Sync from Wiki / SharePoint
- **Backend:** Add `sentinel/oncall/wiki_sync.py` + scheduled job `sync_oncall_rota` (disabled by default via `Settings.oncall_wiki_url` and `switches.py`). Fetches the configured internal wiki/SharePoint Excel/CSV attachment using `get_secret`, parses with existing rota importer, and supports a `dry_run=True` preview endpoint (`POST /api/oncall/sync-preview`).
- **Frontend:** Add "Sync from wiki" + "Preview diff" buttons alongside manual Excel upload in `AlertsView.tsx`.
- **Tests:** `tests/oncall/test_wiki_sync.py`.

### A4. Align `docs/architecture.md`
- Fix path reference `stores/readiness.py` -> `sentinel/readiness.py`.
- Reconcile `security` (`views/security/`) and `status` (`views/status/`) status against "Not planned" notes.
- Reference Plan 15 and Plan 16 under "Plans and status".

---

## Part B: God's View UX & Synchronized Investigation

### B1. Persistent Global Context Bar
- **Frontend:** Extend `EnvContext` into a `ScopeContext` (`env`, `region`, `app`, `host`, `timeRange`) persisted in URL search params / context so navigating between **Home / God's View → Problems → Logs → Metrics → Topology → Fix Actions** preserves the active filter scope without re-selecting.
- **Add "Clear scope" pill** in the header whenever `region`, `app`, or `host` is pinned.

### B2. Brush-Synchronized Investigation Notebook (`/investigate`)
- **Frontend:** Create `views/investigate/InvestigateView.tsx` combining on a single shared time axis:
  1. Metric `TimeSeries` with Plan 15 anomaly bands (`P10–P90` expected envelope)
  2. ClickHouse log-volume histogram + top spiking templates
  3. Trace latency scatter / slow-span markers (when tracing enabled)
  4. ServiceNow & `HostChangeRow` event markers
- **Interaction:** Drag-selecting (brushing) a window on any chart filters the other three panels and updates the URL `?from=...&to=...`.

### B3. Live Edge-Weighted Topology & Node Drawer
- **Backend:** Extend `GET /api/topology` with optional live edge stats (`rps`, `error_pct`, `p95_ms`) aggregated over the active time window from `otel_traces` (when enabled) and `sentinel_probe_*` metrics.
- **Frontend:** Render edge thickness/color from live error/latency and open a slide-over entity drawer on node click (Golden Signals, last 10 error logs, recent changes, blast radius, quick link to full Entity page).

### B4. Release / Change Before-vs-After Diff
- **Backend:** `GET /api/changes/{id}/impact` comparing `[change_at - 60m, change_at]` vs `[change_at, change_at + 60m]` for the affected `app` / `ci`:
  - Error rate, P95 latency, CPU/memory delta
  - Newly appearing log templates after `change_at`
- **Frontend:** Render a side-by-side "Before vs. After" card inside `ChangesView.tsx` and the Correlation Problem detail panel.

---

## Part C: Control Plane, Runbooks & SLO Burn-Rate

### C1. Diagnostic-First Multi-Step Remediation Runbooks
- **Backend:** Extend `actions/` (`RunbookDef` in app YAML alongside single `ActionDef`) to support ordered steps:
  1. `diagnostic` step (e.g., capture thread/heap dump, tail last 500 log lines, snapshot `ss`/`netstat`) stored as an artifact attached to `ActionRunRow`
  2. `remediate` step (e.g., drain Avi pool -> restart service)
  3. `verify` step (run URL/health check and wait for recovery)
- Preserve existing 4-eyes approval (`ApprovalsView`), `3 runs / component / hour` circuit breaker, and audit logging.
- **Frontend:** Step-by-step progress timeline and downloadable diagnostic snapshot in `ApprovalsView` / `FixActionsView`.

### C2. Remote `otelcol` Config Validation & Canary Wave Rollout
- **Backend:** Add `POST /api/collectors/config/validate` (dry-run `otelcol validate` / schema check) and `POST /api/collectors/rollout` using `deploy_waves.py` (wave 1 canary -> health check gate -> remaining waves). Pause/abort automatically if `otelcol_process_uptime` drops or exporter error rate spikes.
- **Frontend:** Config editor + wave rollout status tracker in `CollectorsView.tsx` (admin-only).

### C3. Multi-Window SLO Burn-Rate Alerting
- **Backend:** Extend `slos` evaluation job to compute fast-burn (`1h` + `5m` windows) and slow-burn (`6h` + `3d` windows) error-budget consumption rates. Emit SLO burn alerts into `AlertEventRow` and `ProblemRow` when both windows breach.
- **Frontend:** Show burn-rate badge and remaining error-budget runway on `SlosView.tsx`.

### C4. Alert Rule 7-Day Backtest & Flap Detection
- **Backend:** `POST /api/alerts/rules/backtest` evaluates a draft rule expression against the last 7 days in VictoriaMetrics/ClickHouse and returns `{ fire_count, estimated_pages_per_day, sample_timestamps }`. Add flap suppression (`min_state_duration_s`) in `alerts/engine.py`.
- **Frontend:** Add "Preview over 7d" button in the alert rule editor.

---

## Part D: Telemetry Efficiency, Network/K8s Depth & Collaboration

### D1. ClickHouse Logs-to-Metrics Extraction Rules
- **Backend:** Define `LogMetricRule` (in `inventory` / admin UI): match a ClickHouse template/query and emit a VictoriaMetrics counter (`sentinel_log_rule_matches_total{app, rule}`) every minute so long-term 90d/365d trend dashboards do not scan raw logs.
- **Frontend:** Rule builder + active counters list in `LogsView.tsx` / `SettingsView.tsx`.

### D2. K8s Events & East-West Network Health
- **Backend:**
  - Ingest K8s warning events (`OOMKilled`, `Evicted`, `CrashLoopBackOff`, `FailedScheduling`) and `container_cpu_cfs_throttled_periods_total` into `api/kubernetes.py`.
  - Extend `probe/` and `api/hosts.py` / `api/avi_nas.py` with NIC packet drops, TCP retransmits, and DNS lookup latency (`sentinel_probe_dns_ms`).
- **Frontend:** Add "Events & throttling" tab in `KubernetesView` and "Network health" section in `HostPage` / `NetworkEdgeView`.

### D3. Reachability-Ranked CVE Prioritization
- **Backend:** Cross-reference `CveFindingRow` with Plan 15's discovered running processes (`B1`) and Avi VIP exposure (`kind == "avi_vs"`), adding `reachable: bool` and `exposure: "vip" | "internal" | "dormant"` to `GET /api/security`.
- **Frontend:** Default sort by `reachable` + `CRITICAL/HIGH` in `SecurityView.tsx` with an "Exposed & loaded" filter pill.

### D4. Auto-PIR Export & Bidirectional ChatOps
- **Backend:**
  - `GET /api/problems/{id}/pir` generates a structured Markdown Post-Incident Review (first anomaly, root cause, blast radius, correlated changes, actions run, MTTR).
  - `sentinel/notify/chatops.py`: signed webhook receiver for Slack/Teams interactive buttons (`Acknowledge`, `Open Logs`, `Request Fix`) respecting RBAC and audit log.
- **Frontend:** "Export PIR" button in `CorrelationView` / `IncidentsView`.

---

## Part E: `stg_demo`, Tests & Verification

- **E1 (`stg_demo`):** Extend `sentinel/demo/catalog.py`, `logs.py`, and `seed.py` with:
  - Sample multi-step runbook execution + attached diagnostic output
  - Sample SLO burn-rate events, K8s `OOMKilled` event, DNS/TCP drop metrics, and reachable vs. dormant CVEs
  - Sample change before-vs-after delta for `DEMO-CHG-001`
- **E2 (Verification):**
  - Backend: `.venv\Scripts\pytest.exe -q` (must stay 100% green, including `tests/test_no_fake_data.py` and `tests/demo/`).
  - Frontend: `npx tsc -b`, `npx vitest run`, `npx eslint .`.
  - Playwright: extend `e2e/demo.spec.ts` and `e2e/perf.spec.ts` to cover `/investigate`, Versions donuts, Before/After change diff, and PIR export.

---

## Recommended Order of Work

1. **Part A** (`architecture.md` alignment, Versions donuts, SSO, wiki rota sync) — closes existing doc gaps first.
2. **Part B** (Global context bar, `/investigate` notebook, live edge-weighted topology, change before/after diff) — delivers the unified God's View & investigation UX.
3. **Part C** (Diagnostic-first runbooks, canary `otelcol` rollout, SLO burn-rate, 7d alert backtest) — completes the control plane.
4. **Part D** (Logs-to-metrics, K8s events & east-west network, reachability CVEs, PIR export & ChatOps).
5. **Part E** (`stg_demo` coverage + full backend/frontend/Playwright verification).
