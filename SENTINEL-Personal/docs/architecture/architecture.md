# SENTINEL architecture (agreed design)

Written 5 Dec 2026 from the design doc (29 Nov 2026), the decisions made since, and the code in this folder.
Part 1 is the short version for Praveen. Part 2 is the technical summary for Antigravity and other builders.
If this file and the code disagree, the code wins; tell Claude so this file can be fixed.

---

## Part 1: The simple version

### What SENTINEL is
- One place where admins, SRE and management see the health of all our DevOps apps and everything they run on: servers, databases, Avi, NAS, Kubernetes and URLs.
- Users are admins, management and SRE only, not developers.
- It collects its own data. Splunk, Dynatrace and OpenSearch are not needed; Dynatrace problems can be added later as an optional source.

### Where it runs
- **2 Windows VMs, one per site.** Each runs the whole SENTINEL app: web UI and API, background worker, data gateway and a metrics store. If one site fails, the other VM keeps working.
- **2 RHEL 9 VMs, one per site, plus 1 small coordinator VM** for the log store (ClickHouse), because it has no Windows version. Logs are copied to both.
- **PostgreSQL** (already ordered) keeps SENTINEL's own data: settings, alerts, problems, approvals, audit.
- **Avi VIP and the domain URL** give users one address for both sites.
- **NAS** holds nightly backups and the long-term log archive.
- Sizing: about 50 GB of logs a day, searchable for 30 days.

### How data gets in
- A small **agent** on every server (Windows and Linux) sends CPU, memory, disk, network and important logs.
- The **worker** also asks things directly: app APIs (Jenkins, Bitbucket, Artifactory and the rest), URLs, Avi, NAS, databases, Kubernetes, ServiceNow changes.
- **Custom Python checks** cover anything else, such as licence expiry read from a web page.
- Passwords and secrets are removed from logs before they are stored. **No log leaves our network.**

### How we describe our estate
- One **YAML file per app**: its components, owners, ServiceNow CI, key signals, important log patterns, fix actions and target versions.
- One **hosts file per app** (`hosts/<app>.ini`, Ansible style) for the long server lists, split by Windows/Linux and by role.
- `shared.yaml` for things many apps share (LDAP, SSO, Kubernetes clusters, Avi controllers, NAS filers).
- The team edits these in Git; SENTINEL reloads them every minute. A broken file never wipes the last good data.
- Every app, component, collector and view can be switched on or off, or paused, from the UI.

### What it does with the data
- Every minute it works out each component's status: Healthy, Warning, Critical, Maintenance or Disabled. A component that is down without a failed check says why: No data (never sent any), Stale (data stopped arriving) or Unreachable (SENTINEL cannot connect). All three count as down, like Critical.
- It **groups related alerts into one problem** and points at the most likely root cause, using the dependency map (app → server → database, Avi, NAS, shared items) and recent ServiceNow changes.
- It **predicts** trouble: disks filling up, certificates and licences expiring, unusual error or latency trends.
- **Maintenance windows** stop paging for the components they cover.
- Ask SENTINEL and the "explain" buttons use **our internal AI** only.

### People, approvals and actions
- Sign-in with **AD/LDAP** (SSO is being added). Roles come from AD groups: viewer, operator, manager, admin.
- A problem becomes an **incident request**. When approved, SENTINEL creates **two linked ServiceNow incidents**: one for our team, one for the owning team.
- **One-click fixes** (Jenkins jobs or scripts listed in the YAML) need approval too.
- Approval rule: operator first, then a **different** manager for fix actions and P1/P2. Low-risk fixes need only the operator. An emergency override is allowed, and management is told.
- Unacknowledged critical alerts escalate by email to the on-call person from the rota.
- Secrets come from **CyberArk** (Conjur later). Nothing secret is stored on disk.

### What you see
- About 35 views in 8 menu groups: Overview, Respond, Observe, Investigate, Plan & prevent, Report, Administer, Demo.
- Four clocks (SG, IST, London, New York), the PROD/STG switch, the time range, Quick search (Ctrl+K) and Find asset.
- **Leadership** (Report > Leadership): one page on our DevOps tools (SLO, P1/P2, response times, change failure rate, DR tests, CVEs past SLA, expiring certificates and licences, top risks) and the **Shared infra: not ours, affects us** tab: infra other teams own (servers, DB, Avi, NAS, LDAP/SSO, K8s), watched by default from our side, with how many incidents each item caused our tools and the details.
- Every tile either shows data or says why it is empty (Data readiness page).
- A **stg_demo** sample-data mode fills every screen for checking and demos. It is switched off for production.

### What comes later (phase 2)
- **Code-level tracing** (Java agent → transactions, slow calls, service map) is built but **off by default**. It is switched on per app when ready.
- Not planned: autonomous fixing without approval. (CVE scanning `views/security/` and status page `views/status/` are built as optional/phase-gated views.)

---

## Part 2: Technical summary for Antigravity

**Rules:** work only in this local folder, never run git, keep all tests green. The sample at `..\sentinel-webdesign` is reference only; never copy it.

### Stack
- Back end: Python 3.12, FastAPI + Uvicorn (API), a job runner (`sentinel/worker.py`), SQLAlchemy 2 + Alembic, PostgreSQL 16.
- Front end: React 18 + TypeScript + Vite, React Router, uPlot, `@tanstack/react-query`. Built UI is served by the API from `frontend/dist`.
- Stores: VictoriaMetrics (2 nodes, every write to both), ClickHouse (2 replicas + Keeper; tables for logs and `otel_traces`).
- Gateway: OpenTelemetry Collector contrib (pinned in `deploy/versions.json`). OTLP/HTTPS 4318, Avi syslog 5514, redaction from `config/redaction.yaml`. Config rendered by `sentinel render-gateway` and the `gateway_config` job when switches change.
- Agents: otelcol per host (Windows or Linux template, OS from the hosts file) plus `probe/` (localhost vs VIP, NAS latency, NTP, packages, connections). Rendered by `sentinel agents render`; rolled out with `pre-req/02-agent-and-probe/` (Ansible or `Invoke-Wave.ps1`).
- Windows services through WinSW: `victoriametrics`, `otelcol-gateway`, `sentinel-api`, `sentinel-worker`. Install with `pre-req/01-windows-services/install.ps1`; control with `sentinel.ps1`. Dev: `sentinel-launch --env sentinel.dev.env all`.
- Ports and flows: `sentinel ports` lists every flow for your settings and inventory (switched-off apps left out); `infra/deploy/PORTS.md` is that list for the example inventory, kept current by a test.

### Code map (backend/sentinel)
- `inventory/`: pydantic models (`AppFile`, `Component`, `NodeGroup`, `SharedItem`), loader (YAML + `hosts/<app>.ini` with `hosts_from`), `depmap.py` dependency map, discovered links (migration 0020), `correlation.yaml` settings.
- `envscope.py`: PROD/STG(/stg_demo) scoping via the `X-Sentinel-Env` header; inventory, metrics (`extra_filters`) and logs filtered per environment.
- `packs/`: one pack per vendor app (`poller`, `signals`, `counts`, tabs). Unconfirmed vendor endpoints are YAML `endpoints:`.
- `collect/`, `jobs/registry.py`: pollers and scheduled jobs (status, alerts, correlation, changes sync, predictions, reports, backups, retention, escalation, discovery).
- `health/`: status rollup with switches (codes 0 healthy, 1 warning, 2 critical, 3 maintenance, 4 disabled). No data, stale and unreachable are written as 2 (down) and named in `sentinel_component_down_kind` (1 no data, 2 stale, 3 unreachable, 0 none); APIs keep `status: critical` and add `down_kind`.
- `correlate/`: problem grouping, shared-item rules, change links, `tuning.py` (verdict-based weights), `risks.py` (At risk), `missed.py`.
- `itsm/`: ServiceNow client (changes, incident pair; incidents carry priority, resolved time, parent incident). `sharedinfra.py`: which incidents on shared items hit our apps (SENTINEL problem root, owner INC on the shared CI overlapping our alerts/INCs within 60 min, or linked INCs; merged, counted once). `drtests.py`: optional `inventory/dr-tests.yaml`. APIs `/api/leadership` and `/api/shared-infra` (view `leadership`). `approvals/`, `actions/` (Jenkins, WinRM, SSH executors with breaker), `maintenance.py`, `oncall/`.
- `auth/`: LDAP (ldap3), roles from AD groups, `require_role`. `secrets/`: CCP provider (`get_secret`), env provider only for dev/staging.
- `ai/`: OpenAI-compatible client to the internal URL, host allow-list.
- `stores/`: metrics, logs and traces clients with node failover. `readiness.py`: why each data source is empty.
- `demo/`: stg_demo seed data only. No fake data anywhere else (`tests/test_no_fake_data.py`).

### Data flow
1. Agents/K8s/Avi → gateway → VictoriaMetrics (both) + ClickHouse. Worker pollers → VictoriaMetrics and PostgreSQL (`PackFactRow`, counts, versions, licences).
2. Each minute: status per component (`sentinel_app_status`), alert rules, correlation into `problems`, change matching.
3. Problem → approval request → (operator, then manager where required) → two linked ServiceNow incidents. Fix actions use the same approval flow and run through `actions/`.
4. UI → `/api/*` (role-checked, view-gated by Features switches, env-scoped, `/api/bootstrap` startup bundle, React Query + `sessionStorage` cache, idle prefetch, and `@cached_view` server cache) → stores and PostgreSQL. When the API is down, `ServiceUnavailablePage` / `unavailable.html` handles fallback + auto-retry.

### Non-negotiables
- Secrets only via `get_secret` (CyberArk CCP in prod; prod refuses `env` provider and the `fake` directory). Never in YAML, hosts files, env files or the DB.
- Logs and prompts never leave the network; AI only to allow-listed internal hosts.
- Two-person approval for fix actions and P1/P2; same person cannot approve twice (except the named exclusion list); every action audited.
- Every screen shows real data or an honest empty state with its reason.
- Switches (app, component, collector, view, rule) must take effect everywhere: status, alerts, gateway config and APIs.

### Plans and status
- Plans 1–12: built. Plan 11 lives on as `docs/rollout/go-live-checklist.md`.
- Plan 13 `docs/performance-and-demo-plan.md`: fast tiles, caching, stg_demo.
- Plan 14 `docs/plan-14-goal-completion.md`: data readiness, auto discovery, correlation quality, tracing (phase 2, off by default). Built 5 Dec 2026.
- Plan 15 `docs/plan-15-deep-analysis.md`, Plan 16 `docs/plan-16-control-plane-and-closing-gaps.md`, and consolidated Plan 17 `docs/plan-17-consolidated.md`: anomaly engine v2, process/JVM/PG query analysis, OpenSearch-level log query language, God's view, runbooks, canary rollout, alert backtest, reachability CVEs, and PIR/ChatOps.
- 17 Dec 2026: Leadership view + shared-infra incident counts built (`docs/architecture/leadership-view-mapping.md`, sample `leadership-view-sample.html`). Menu 33 entries.
- 20 Dec 2026 ship round (Claude): credential expiry job wired to Certificates & licences, At risk and Leadership; action templates usable from app YAML; staging targets labelled for PROD/STG scope; legacy links keep query values. Round 3: alert rules fire when any series breaches (was first series only); Jenkins build agents mapped to controller/OC across all OCs; Nexus IQ active/passive from the Avi pool; Bitbucket mirror lag from mirrorServers. Report and the list of final-plan items still open: `docs/validation/ship-round-1220.md`.
- Validation history: `docs/validation/e2e-validation-2026-12-06.md` and `docs/validation/validation-test-plan.md`.
- Built since initial draft: SSO sign-in (`auth/sso.py`), Versions page donut charts (`VersionsView.tsx`), wiki/Confluence rota sync (`oncall/sync.py`), Glass Dashboards (`ConsoleOverviewView`, `ScorecardView`, `DependenciesView`, tabbed `SecurityView` + `ServiceUnavailablePage`), and bidirectional ChatOps (`api/chatops.py`).
- Remaining plan sprint (21 Dec 2026): Alembic `0031_alert_noise` (`alerts.noise`, `Ack as noise`, Leadership alert precision), `audit_export` daily job (`00:45 UTC`) and `before`/`after` audit diffs (`api/maintenance.py`, `api/alerts.py`, `api/problems.py`, `api/anomalies.py`, `auditDiff.ts`), per-user view usage tracking (`0029_view_usage`, `AccessAuditView` Usage tab), Excel/CSV external charts (`config/excel-charts.yaml`, donut support), `Component.freshness_seconds`, `avi_pool_member_up` from real Avi runtime responses, Probe TLS/retrans/boot-time/cert-store depth (`checks/host_depth.py`, `checks/cert_store.py`, `checks/paths.py`), `sentinel paths --export`, missing pack rules/fixtures (`aquasec`, `argocd`, `argoworkflows`, `generic`, `github`, `internal_service`, `performancecenter`), `build_diagnosis_evidence()` in `correlate/rootcause.py`, `GET /api/apps/{app_id}/ai-usage` (`api/ai_usage.py`), Drain3 `log_template_state` persistence, `check_action_secret_separation()`, `at_risk_days` in `correlate/risks.py`, and E5.3 resilience tests (`test_resilience_e5.py`).

<!-- claude-docs-sync-1220 -->
## Part 3: changes from the 20 Dec ship rounds (code as of round 13)

- **Health states (C2):** the evaluator tells `no_data`, `stale` (data stopped within 24 h) and `unreachable` (DNS, refused, timeout, TLS, breaker open) apart. All are written as down (code 2) plus `sentinel_component_down_kind` (0 none, 1 no_data, 2 stale, 3 unreachable). They **count as downtime** in SLOs and reports (Praveen, 20 Dec). APIs keep status `critical` and add `down_kind`; the UI shows Stale / Unreachable / No data.
- **Module names (G1):** plan-named files removed. Tables live in `predict/model_state.py`, `renewals.py`, `event_intake.py`; routes in `api/network_paths.py`, `api/renewals.py`, `api/ingest_events.py`; self-SLOs in `selfslo.py` + `api/platform.py`.
- **Worker jobs added:** `credential_expiry` (CyberArk PVWA read-only + manual list, expiry ladder 30/15/7/1), `verify_fix_runs` (fix-action recovery check), series budget, URL checks with budgets, parallel pack polling (`pack_poll_workers`).
- **API guardrails (C4):** per-user rate limits (`ratelimit.py`, 429 + `Retry-After`), error body `{error, detail, request_id}`, metrics range cap 90 days, log searches over 24 h need a filter.
- **Caching (F2):** `CacheInvalidationMiddleware` (`api/cache.py`) clears cached reads after writes; app map and estate graph cached 15 s per API process.
- **Logs (F1, F3, F9):** live tail uses a cursor; one plain word uses `hasTokenCaseInsensitive` (exporter index `idx_lower_body`). Optional ClickHouse additions (`infra/pre-req/03-clickhouse-rhel/sql/`): `app`/`component`/`host` MATERIALIZED columns with skip indexes and the `otel_logs_volume_1m` rollup. Used only when `SENTINEL_LOGS_STORED_COLUMNS=true` **and** present; otherwise the store falls back by itself.
- **Server page (F7):** reads the real otelcol 0.160 names (`system_cpu_utilization_ratio`, `system_memory_utilization_ratio`, `system_filesystem_utilization_ratio`, `system_network_io_bytes_total`); pseudo file systems (squashfs, tmpfs, ISO) excluded.
- **UI (F5, F6):** times in `SENTINEL_UI_TIME_ZONE` (IST), shared labels and glossary tooltips, viewer role hides Run / New window buttons, column chooser per table.
- **Migrations:** `0029_view_usage`, `0030_alerts_open_component` (partial index, CONCURRENTLY). Later ones are listed in `docs/validation/remaining-plan-progress.md`.
- **Still open:** see [implementation-plan-final-remaining.md](implementation-plan-final-remaining.md).
