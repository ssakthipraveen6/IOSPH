# Project Sentinel (`sentinel-webdesign`) — Agent Context & Functionalities Reference

> **Purpose:** Self-contained context file for sharing with Claude / AI agents. Summarizes all implemented functionalities, architecture, data stores, integrations, API surface, background jobs, UI views, and engineering guardrails of **Project Sentinel**.

---

## 1. Executive Summary

**Project Sentinel** is an enterprise, on-premises **Observability, Root-Cause Analysis (RCA), and Autonomous Recovery** platform for a DevSecOps toolchain (17+ applications including CloudBees Jenkins, TeamCity, Bitbucket, GitHub, JFrog Artifactory, Argo CD, Argo Workflows, SonarQube, Fortify, Nexus IQ, AquaSec, OTKR, Performance Center, etc.) and its underlying infrastructure (Linux/Windows hosts, Kubernetes, Docker, AVI/NSX ALB load balancers, NAS/NFS/S3 storage, Oracle/SQL Server/PostgreSQL databases, eLDAP/SSO).

- **Stack:** Node.js 24 (`backend/server.js`, Express + `ws` WebSockets) + React 19 / Vite SPA (`frontend/`, prebuilt into `frontend/dist`).
- **Hosting Model:** Windows Server behind VMware NSX ALB (AVI) + IIS (`web.config` via `HttpPlatformHandler`) or Windows Scheduled Task (`install_service.ps1`), running as a 2-node HA pair with PostgreSQL advisory-lock leader election (`database/leader_lock.js`).
- **Core Truthfulness Rule:** Never fabricate telemetry in `prod` or `staging`. Missing data returns `null` / `DATA_UNAVAILABLE`; failed credentials return `AUTH_FAILED` (never masked as an outage). Only the isolated `demo` area (`/api/demo`) uses sample data.

---

## 2. Core Functionalities by Domain

### 2.1 Telemetry Ingestion & Collection (`metrics_collection/`, `agent/`, `deployments/`)
- **Dual Ingestion Model:**
  - **Push (OTLP + Heartbeat + Custom Metrics):**
    - OpenTelemetry OTLP push (`POST /v1/metrics`, `otlp_metric_normalizer.js`) supporting hostmetrics, process, JVM, Docker, and DB receivers.
    - Agent heartbeat & dynamic config (`POST /api/v2/shipper/heartbeat`, `backend/routes/agentRoutes.js`).
    - Custom metrics line-protocol ingest (`POST /api/v1/metrics/ingest`, `backend/routes/customMetricsRoutes.js`, `line_protocol.js`).
  - **Pull (Tiered Coordinator):** `collector_coordinator.js` runs on the leader node across 3 tiers (10s apps+logs, 30s/120s infra) with `SENTINEL_ROLE` sharding, concurrency limiting, and per-target circuit breakers (`circuit_breaker.js`).
- **Application Collectors (`metrics_collection/real/applications/`):** 16+ dedicated collectors (`argocd`, `argoworkflows`, `artifactory`, `bitbucket`, `bitbucket_external`, `fortify`, `github`, `jenkins` + per-controller `jenkins_topology.js`, `mcp`, `nexusiq`, `otkr`, `performance_center`, `sonarqube`, `teamcity`, plus generic `url_probe_collector.js`).
- **Infrastructure Collectors (`metrics_collection/real/infrastructure/`):** `avi_collector.js`, `database_collector.js`, `docker_collector.js`, `k8s_collector.js`, `linux_collector.js`, `windows_collector.js`, `nas_collector.js`, `s3_collector.js`, `sso_collector.js`, `network_collector.js` (TCP/DNS/TLS/TTFB/cert expiry), `node_exporter_collector.js`.
- **Source Arbitration (`source_arbiter.js`, `telemetry_provider_selector.js`):** Arbitrates between Dynatrace API v2 (optional, short-lived 30s token provider), OTel agents, and Sentinel probes with 3-sample hysteresis and immediate failover on `AUTH_FAILED`.
- **Endpoint Agent & Packaging (`agent/`, `deployments/`):**
  - Custom `otelcol` builder, `sentinel-probe` (localhost URL checks, NAS read/write/list/stat latency, NTP offset, file-handle & TCP state), and `osquery` packs (processes, services, certificates, packages, file changes, security).
  - Packaged as Linux RPM/DEB (`nfpm`), Windows MSI (`wix`), systemd units, Ansible playbooks (wave rollout + rollback), PowerShell/SCCM scripts, and Kubernetes DaemonSets / Helm chart (`deployments/k8s/sentinel-agent`).
  - **Process Cardinality Guard:** Keeps full-resolution process metrics for top-10 processes per host plus manifest-named processes; aggregates the rest.

### 2.2 Log Management, Parsing & Archival (`logs_collection/`, `database/log_store.js`)
- **Collection & Redaction:** Fluent Bit / Fluentd tailing (`fluentd_log_collector.js`) with persistent tailing and PII/PAN/token redaction filters (`deployments/fluentbit_configs/`).
- **Parsing & Fingerprinting (`log_parser.js`):** Normalizes log levels, extracts structured fields, and generates message fingerprints for error grouping.
- **Storage & Search:** ClickHouse / PostgreSQL log store (with in-memory buffer), keyset pagination, and parameterised search (`backend/routes/perimeterRoutes.js`, `LiveLogsStreamTable.jsx`).
- **S3 Archival (`s3_archiver.js`, `s3_client.js`):** Daily compression and upload of aged logs to S3 using native Node `crypto`/`https` AWS Signature V4.

### 2.3 AI Analysis, Anomaly Detection & Predictive Analytics (`ai_analysis/`, `analytics/`)
- **Hour-of-Week Baselines (`baselines.js`):** Computes median & MAD (Median Absolute Deviation) per `(env, entity, metric, hour-of-week 0..167)` over a 4-week lookback window for robust z-score anomaly detection.
- **CUSUM Change-Point Detection (`change_points.js`, `backend/jobs/change_points.js`):** Scans 24h of journey step p95 timings and key metrics every 15m to detect structural step-changes and record events.
- **Log & Metric Anomaly Detection (`real_analyzer.js`):** Rolling z-score baselines and error-pattern detection in server logs.
- **Predictive Runway & Forecasting (`predictive.js`, `analytics/forecast.js`):** Warns when metrics trend toward thresholds; `linearRunway()` computes 7-day and 30-day linear regression forecasts for days until resource exhaustion.
- **SentinelQL (`analytics/sentinelql/`):** Custom observability query language with hand-written lexer, recursive-descent parser, allow-listed AST, and parameterised ClickHouse SQL compiler (`POST /api/v2/query` via `queryRoutes.js`).
- **Internal LLM Assistant (`llm_client.js`, `backend/routes/llmRoutes.js`):** Read-only operational explanations and incident evidence-pack drafting via an internal OpenAI-compatible endpoint, with a redaction pipeline and full audit logging (inert when unconfigured).

### 2.4 Topology Discovery, Correlation & Root-Cause Analysis (`inventory/`, `correlation/`, `ai_analysis/rca_analytics_engine.js`)
- **Multi-Source Entity Graph (`inventory/`):** Builds a unified graph (`VIP -> Product -> Host/Pod -> PVC -> PV -> NFS/Storage -> Database`) from:
  - Declarative YAML manifests (`yaml_source.js`)
  - Incoming OTLP resource attributes (`otlp_source.js`)
  - AVI Vantage virtual services & pool members (`avi_source.js`, `vip_discovery.js`)
  - Kubernetes clusters/nodes/pods (`k8s_source.js`)
  - Jenkins & TeamCity build agents (`jenkins_source.js`, `teamcity_source.js`)
- **Correlation & RCA Engine (`@sentinel/correlation`):**
  - Evaluates rules (a)–(e) diagnosing network/AVI, storage, product, and change-window root causes.
  - Scores hypotheses by fan-out, temporal precedence, graph distance, and change proximity.
  - Groups related active alerts into **Problems** (`problem_store.js`, `backend/jobs/problem_grouping.js`) stored in PostgreSQL and dispatches Microsoft Teams webhook cards (`backend/services/notify/teams.js`).

### 2.5 Alerting, SLOs & Synthetic Golden Journeys (`synthetics/`, `ai_analysis/alert_engine.js`, `backend/services/slo/`)
- **Alert Engine (`alert_engine.js`, `backend/jobs/alert_rules.js`):** Evaluates `threshold`, `baseline`, `absence`, `composite`, and `journey_failure` rules from `config/alerts/*.yaml` every 60s. Supports flapping detection, `acknowledge`, `snooze`, `resolve` (`alertRoutes.js`), and maintenance window suppression (`changeRoutes.js`).
- **SLO & Error Budget (`slo_tracker.js`, `config/slos.yaml`):** Tracks journey objectives, error budgets, and fast (14.4x) / slow (6x) burn-rate alerts.
- **Synthetic Golden Journeys (`@sentinel/synthetics`):** Leader-only canary runner (concurrency 4, `crypto.randomInt` jitter, cascading step skip on failure) supporting:
  - `http` (millisecond timing + assertions)
  - `browser` (headless Playwright with failure screenshots)
  - `git` (async `ls-remote` / `push_reset` with credential isolation)
  - `jenkins` (queue wait & agent allocation)
  - `upload_download` (artifact lifecycle)
  - `product_checks` (Jenkins, TeamCity, SonarQube, Artifactory, ArgoCD, GitHub)
  - Emits W3C `traceparent` spans and step metrics; tracks product versions (`version_tracker.js`).

### 2.6 Autonomous Remediation, Four-Eyes Governance & ServiceNow ITSM (`remediation/`, `backend/routes/governanceRoutes.js`)
- **Jenkins Runbook Execution (`jenkins_trigger.js`, `recovery.js`):** Triggers Jenkins self-healing jobs with a circuit breaker to prevent restart storms.
- **Four-Eyes Segregation of Duties (SoD):** Unless `autonomousMode` is enabled for safe actions, remediations park in `Awaiting-Approval` and require **two distinct approvers** (`SodGovernanceBanner.jsx`, `RemediationView.jsx`).
- **ServiceNow ITSM Integration (`remediation/integrations/servicenow_client.js`):** Bridges Sentinel autonomous recovery and incident management with ServiceNow REST APIs (change management, on-call dispatch, and ServiceNow-ready Evidence Packs).
- **Evidence Packs & Scorecards (`evidenceRoutes.js`, `scorecard.js`, `reportRoutes.js`):**
  - Generates self-contained HTML/PDF incident Evidence Packs for post-mortems and ITSM/external review.
  - Weekly Product Scorecards (availability %, p95 vs prior week, CUSUM change points, top causes, open CVEs) sent to Teams.
  - Monthly Reliability Reports (Toolchain availability %, MTTD, MTTR).

### 2.7 Security, Compliance, Certificates & Fleet Governance (`security/`, `backend/auth/`, `backend/jobs/`)
- **Authentication & Authorization (`backend/auth/`):**
  - eLDAP authentication (`ldap_client.js`) mapping directory groups to Sentinel roles.
  - HMAC-SHA256 JWTs (`session.js`) stored in `httpOnly` cookies (with key rotation & PostgreSQL token revocation).
  - Per-session environment isolation (`prod` | `staging` | `demo`) enforced by `access_policy.js` and `resolveEnvironment()`.
  - Scoped Ingest API Keys (`ingest`, `read`, `gateway`, `admin`, `agent`) via `X-Sentinel-Api-Key` with SHA-256 hash lookup and allowed-environment isolation (`ingest_keys.js`).
- **Secrets Management (`backend/config/cyberark/`):** Fetches credentials from CyberArk Central Credential Provider (`scripts/cyberark_fetch.py`) with `<APPID>_<PURPOSE>` env-var fallback. Zero secrets in YAML.
- **Immutable Audit Trail (`audit_logger.js`):** Logs every mutating API call to `logs/sentinel_audit.log`, PostgreSQL `audit_event`, and stdout for SIEM ingestion.
- **CVE & SBOM Scanning (`security/scanner.js`, `backend/jobs/cve_scan.js`):** Processes CycloneDX/SPDX SBOMs dropped by agents/Jenkins into ClickHouse `cve_findings`.
- **Certificate, Licence & URL Expiry (`expiry_sync.js`, `url_checks.js`, `expiry_store.js`):** De-duplicates certificates by fingerprint across hosts, flags SHA-1 / TLS 1.0, and tracks days remaining.
- **Fleet & Process Health (`fleet_health.js`, `stale_processes.js`, `fleetRoutes.js`):** Detects silent/missing agents, agent version drift, and stale processes.

---

## 3. Data Stores & Schema (`database/`)

| Store | Client / Entry | Purpose |
|---|---|---|
| **PostgreSQL / TimescaleDB** | `database/postgres.js`, `database/migrations/001..019` | Entities, topology edges, alerts lifecycle, problems, recovery runs, users/roles, ingest API keys, revoked tokens, immutable audit events, change windows, scorecards, dashboards, leader lock. |
| **ClickHouse** | `database/clickhouse.js`, `database/clickhouse/migrations/001..008` | High-volume metrics (+ `metrics_1h` rollups), structured logs, distributed spans / OTel traces, events, change points, agent inventory, CVE findings, baselines, expiry items. |
| **S3** | `logs_collection/archival/s3_client.js` | Compressed daily log archives (AWS SigV4). |
| **Local Runtime State** | `.runtime/sentinel_db.json` | Settings and control state only (never metrics). |

---

## 4. Complete Backend REST & WebSocket API Reference (`backend/`)

- **WebSocket (`/ws`):** Broadcasts `init`, `state`, `metrics_tick` (every 5s), and `log` scoped to the client's subscribed environment.
- **Health & Environment (`server.js`):**
  - `GET /healthz`, `GET /readyz`, `GET /api/healthz`, `GET /health`, `GET /api/ping`, `GET /status`, `GET /api/health`
  - `GET /api/environment`, `POST /api/environment`, `GET /api/ui-config`
- **Authentication & Admin (`server.js`, `backend/auth/`):**
  - `GET /api/auth/sso/status`, `POST /api/auth/sso/login` (rate-limited eLDAP login), `POST /api/auth/logout`, `GET /api/auth/me`
  - `GET /api/admin/users`, `POST /api/admin/users`, `PUT /api/admin/users/:id`, `DELETE /api/admin/users/:id` (`Super Admin`)
  - `GET /api/admin/ingest-keys` (`Super Admin`), `GET /api/admin/audit-logs`, `GET /api/admin/sso-logs` (`Super Admin`, `Security Auditor`), `GET /api/audit-log`
- **Ingest & Agent Fleet (`server.js`, `agentRoutes`, `customMetricsRoutes`, `fleetRoutes`):**
  - `POST /v1/metrics`, `POST /api/metrics/otlp` (`ingestKeys('metrics')`)
  - `POST /v1/logs`, `POST /api/logs/otlp`, `POST /api/v2/logs/ingest` (`ingestKeys('logs')`)
  - `POST /api/v1/metrics/ingest` (line protocol), `POST /api/v2/shipper/heartbeat` (`ingestKeys('heartbeat')`)
  - `GET /api/v2/agent/config`, `GET /api/v2/fleet/summary`, `GET /api/v2/fleet/overview`, `GET /api/v2/ingest/health`, `GET /api/v2/sources`
- **Alerts, Problems, SLOs, Evidence & Remediation (`alertRoutes`, `evidenceRoutes`, `governanceRoutes`):**
  - `GET /api/alerts`, `GET /api/v2/alerts`, `POST /api/v2/alerts/:id/ack`, `POST /api/v2/alerts/:id/snooze`, `POST /api/v2/alerts/:id/resolve`
  - `GET /api/problems`, `GET /api/v2/problems`, `GET /api/problems/:id`, `GET /api/v2/problems/:id`
  - `GET /api/problems/:id/evidence?format=html|pdf`, `GET /api/v2/problems/:id/evidence`, `GET /api/problems/attachments/:id`
  - `GET /api/slos`, `GET /api/v2/slos`, `GET /api/slo/status`, `GET /api/scorecards`, `GET /api/v2/scorecards`, `GET /api/v2/reports/reliability`
  - `GET /api/recovery`, `GET /api/v2/remediation/runs`, `POST /api/recovery/trigger`, `POST /api/recovery/approve` (four-eyes), `GET /api/governance/sod-audit`
  - `GET /api/servicenow/active-incidents`, `GET /api/itsm/tickets`, `GET /api/infra-tickets`
  - `GET /api/circuit-breaker/status`, `POST /api/circuit-breaker/reset`, `POST /api/simulate`, `POST /api/metrics/clear`
- **Products, Apps, Components & Synthetics (`productRoutes`, `appMapRoutes`, `componentRoutes`, `healthCheckRoutes`):**
  - `GET /api/products`, `GET /api/products/:id/journeys`, `GET /api/products/:id/runs`, `GET /api/products/screenshot/:traceId/:stepId`
  - `GET /api/v2/apps/:id/map`, `GET /api/v2/components/:kind/:id/metrics`, `GET /api/v2/capacity`, `GET /api/v2/capacity/report`
  - `GET /api/v2/health-checks/overview`, `GET /api/v2/health-checks/:id/history`, `POST /api/v2/health-checks/:id/run`, `POST /api/v2/health-checks/run-all`
- **Infrastructure, Storage, Perimeter, DBs & K8s (`infraRoutes`, `k8sRoutes`, `databaseRoutes`, `storageRoutes`, `perimeterRoutes`, `apmRoutes`):**
  - `GET /api/v2/infra/hosts?os=linux|windows`, `GET /api/v2/infra/hosts/:host/processes`, `POST /api/v2/infra/hosts/:host/processes/:pid/dump`
  - `GET /api/v2/infra/k8s/clusters`, `GET /api/v2/infra/k8s/:cluster`, `GET /api/v2/infra/k8s/:cluster/namespaces/:ns`, `GET /api/v2/infra/k8s/:cluster/workloads/:name`, `GET /api/k8s/mesh`
  - `GET /api/v2/databases/overview`, `GET /api/v2/storage/overview`, `GET /api/perimeter/telemetry`, `GET /api/avi/*`, `GET /api/apm/overview`
- **Logs, Traces, Topology, Correlation & AI (`topologyRoutes`, `traceRoutes`, `queryRoutes`, `dashboardRoutes`, `llmRoutes`):**
  - `GET /api/v2/logs/search`, `GET /api/v2/logs/histogram`, `GET /api/v2/logs/facets`, `GET /api/anomalies`
  - `GET /api/v2/traces`, `GET /api/v2/traces/:id`, `GET /api/traces/:traceId`
  - `GET /api/v2/topology/:productId`, `GET /api/v2/entities`, `GET /api/v2/entities/:id`, `GET /api/v2/entities/:id/graph`
  - `GET /api/v2/rca/hypotheses`, `GET /api/v2/rca/hypotheses/:id`, `POST /api/v2/rca/hypotheses/:id/verdict`, `GET /api/v2/rca/blast-radius`, `GET /api/v2/rca/history`, `GET /api/rca-correlation`, `POST /api/v2/correlation/trigger`
  - `POST /api/query` (SentinelQL), `GET/POST/PUT/DELETE /api/dashboards/*` (+ `/export`, `/import`)
  - `GET /api/v2/ai/status`, `POST /api/v2/ai/explain`, `POST /api/v2/ai/draft-evidence`
- **Governance, Security, Expiry, Config, Console & Demo (`changeRoutes`, `expiryRoutes`, `securityRoutes`, `platformRoutes`, `consoleRoutes`, `demoRoutes`):**
  - `GET/POST /api/v2/changes/windows`, `POST /api/v2/changes/windows/:id/close`, `POST /api/v2/changes/events`, `GET/POST /api/v2/events`
  - `GET /api/v2/expiry`, `GET /api/v2/expiry/checks`, `GET /api/v2/urls/checks`
  - `GET /api/v2/security/summary`, `GET /api/v2/security/sbom`, `GET /api/v2/security/vulnerable-hosts`
  - `GET /api/v2/platform/health`, `GET /api/v2/jobs/status`, `GET /api/v2/config/preflight`
  - `GET /api/yaml/all`, `GET /api/yaml/app/:id`, `GET /api/yaml/raw`, `GET /api/yaml/config-check`
  - `GET /api/misc/rota`, `POST /api/misc/rota`, `POST /api/misc/rota/shift`, `POST /api/misc/rota/upload`, `GET /api/misc/rota/template`, `GET /api/misc/dynatrace-problems`
  - `GET /api/v2/console/:screen`, `GET /api/v2/console/app/:id`
  - `GET /api/demo/{home,problems,problems/:id,alerts,products,products/:id,avi,databases,kubernetes,hosts,topology,evidence/:id,dashboards,correlation,apm,governance,console/:screen}`
- **Leader-Only Scheduled Jobs (`backend/jobs/`):** `alert_rules` (60s), `problem_grouping` (60s), `fleet_health` (60s), `vip_probes`, `avi_overhead`, `change_points` (15m), `cve_scan` (daily), `expiry_sync`, `stale_processes`, `url_checks`, `scorecard_weekly` (Monday 06:00).

---

## 5. Complete Frontend Views, Tiles, Panels & Actions (`frontend/src/`)

Shell (`App.jsx`): Sidebar organized into **7 `NAV_GROUPS`**, URL router (`useUrlRouter.js` with legacy tab aliases), per-session `PRD`/`STG` environment switcher, `Ctrl+K` Global Entity Search, `Cmd/Ctrl+Shift+R` jump to Problems, timezone clocks (SG/IST/EST/GMT), and `EntityDrillDownPanel` slide-over.

### 5.1 Overview
- **Scorecard (`home` → `HomeScorecardView.jsx`):**
  - 3 summary `StatTile`s (Weekly Availability, Active Problems, Open CVEs) + `DataTable` of all 17 products: `Product Toolchain`, `Availability`, `p95 Journey Latency`, `Change Points`, `Open CVEs`, `Dominant Cause Layer`, and drill-down action button.

### 5.2 Respond
- **Problems (`problems` → `ProblemsView.jsx`):**
  - `DataTable` of grouped incidents (`Problem ID`, `Severity`, `Incident Title`, `Diagnosis Layer`, `RCA Confidence`, `Folded Alerts`, `Evidence Pack` HTML/PDF download buttons) + detail drawer.
- **Alerts (`alerts` → `AlertsView.jsx`):**
  - Filterable `DataTable` (`Alert ID`, `Severity`, `Component`, `Summary / Reason`, `Lifecycle Status`, `Actions`) with `Acknowledge`, `Snooze`, and `Resolve` buttons.
- **SLOs (`slos` → `SloErrorBudget.jsx`):**
  - Service Level Objectives & Error Budgets per product/journey (target, actual, remaining error budget, burn rate).
- **Evidence Packs (`evidence` → `EvidencePacksView.jsx`):**
  - `DataTable` (`Problem ID`, `Incident Title`, `Severity`, `Identified Cause`, `Evidence Pack & AI`) with HTML/PDF export and **Evidence Pack AI Summary** modal (`POST /api/v2/ai/draft-evidence`).
- **Remediation (`remediation` → `RemediationView.jsx` + `SodGovernanceBanner.jsx`):**
  - Four-eyes SoD approval banner for `Awaiting-Approval` runs (two distinct approvers), autonomous mode toggle, runbook trigger controls, and execution history table (`/api/v2/remediation/runs`).
- **On-Call (`on_call` → `MiscOperations.jsx`):**
  - Team on-call shift schedule & escalation rota (view, edit shift, CSV upload/template download) + **Dynatrace Active Open Problems** (Davis AI feed).

### 5.3 Observe
- **Applications (`applications` → `AppMapView.jsx` + `ComponentRouter.jsx` + `ComponentPage.jsx`):**
  - End-to-end layered map per application (`Users -> DNS -> AVI VIP -> SSO -> App Servers -> Storage -> DB -> Dependencies`). Clicking any node opens `ComponentPage` with `1h`/`24h`/`7d` selector, `Resource Capacity & Runway` (`CapacityBar`), `Telemetry & Metrics` (`TimeSeriesPanel`), `TopNTable`, and `Members & Instances` (`StatusGrid`).
- **Products (`products` → `ProductPage.jsx`):**
  - Product selector + `1h`/`24h`/`7d` window + 6 KPI tiles (`Runs`, `Success rate`, `p95 latency`, `p50 latency`, `Failures`, `Last run`), expandable Golden Journeys with step-by-step latency/status, recent execution runs, and failure screenshot modal.
- **Hosts (`hosts` → `FleetExplorerView.jsx`):**
  - Fleet coverage & agent status (`Reporting`, `Silent`, `No agent`, `Unknown`), `Agent version distribution` panel, host table with entity inspect button.
- **Linux / Windows (`infra_linux`, `infra_windows` → `HostListView.jsx` + `HostDetailView.jsx`):**
  - OS-filtered host list (CPU, memory, disk, agent state) drilling into `HostDetailView` with 6 tabs: `Overview` (System Info + Agent Telemetry), `Resources`, `JVM Telemetry`, `Processes & Capacity` (`CapacityBar` + Top Processes + thread/heap dump action), `Logs`, and `Changes & Security`.
- **Health Checks (`health_checks` → `HealthChecksView.jsx`):**
  - Synthetic endpoint availability matrix with `Run All` and per-check `Run` + history drawer.
- **Certificates & Licences (`expiry` → `ExpiryView.jsx`):**
  - Deduplicated TLS/SAML/secret/licence expiry inventory with `CapacityBar` days-left indicators and URL validity checks.
- **Capacity & Runway (`capacity` → `CapacityView.jsx`):**
  - Resource saturation and 7d/30d linear runway forecast (`CapacityBar` per host/filesystem/DB).
- **Storage (`storage` → `StorageView.jsx`):**
  - `15m`/`1h`/`6h`/`24h` selector, 4 `StatTile`s (including `Worst Read p95`, `Worst Write p95`), `NAS Shares` `DataTable`, and `Storage-Layer Journey Steps` `DataTable`.
- **AVI (`avi` → `EdgePerimeterView.jsx` + `LiveLogsStreamTable.jsx`):**
  - Virtual services, VIP probe timings (DNS/TCP/TLS/TTFB), 3 `DonutChart`s (`failuresByHost`, `statusDistribution`, VIP breakdown), and live edge logs table linked to traces.
- **Databases (`databases` → `DatabaseView.jsx`):**
  - 3 overview `StatTile`s (`Databases`, `Sessions`, `Stored Size`) + `Database Instances` `DataTable` (`Database`, `Engine`, `Sessions`, `Cache Hit %`, `Locks`, `Idle Locks`, `Replication Lag`, `Size`, `Backup Age`, `Last Seen`). Drilling into a DB shows 4 `StatTile`s (`Buffer Cache Hit`, `Active Sessions`, `Idle in Transaction`, `Backup Age`) + `Storage & Tablespace Capacity` (`CapacityBar`s).
- **Kubernetes (`kubernetes` → `KubernetesMeshView.jsx` + `NodeHoneycombMesh.jsx`):**
  - Multi-level drill-down: `Discovered Kubernetes Clusters` -> Cluster (`Cluster Nodes & Mesh Conditions` honeycomb, `Resource Quotas`, `Persistent Volume Claims (PVC Fill)`) -> Namespace (`Workloads`, `Pods`) -> Workload (`Workload Summary`, `Active Pods`).
- **Logs (`logs` → `LogExplorerView.jsx`):**
  - `15m`/`1h`/`6h`/`24h`/`7d` selector, full-text/facet search, log volume histogram, facet filters, and keyset-paginated log table.

### 5.4 Explore
- **Topology (`topology` → `BlastRadiusView.jsx` + `UnifiedCorrelationTimeline.jsx` + `RcaDashboard.jsx`):**
  - Multi-layer dependency graph, RCA hypotheses with `Confirm`/`Reject` verdict buttons, blast-radius affected entities, `Multi-Track Correlation Timeline` (`1h`/`6h`/`24h`/`7d`), and `Root Cause Analytics (RCA) Graph` + ServiceNow change/ticket correlation.
- **Traces (`traces` → `TracesView.jsx`):**
  - Distributed W3C trace listing and span latency waterfall view.
- **Dashboards (`dashboards` → `DashboardBuilderView.jsx`):**
  - Custom dashboard CRUD, widget builder, SentinelQL query integration, and JSON export/import modal.

### 5.5 Govern
- **Access (`access` → `AdminManagement.jsx`):**
  - `Registered Accounts & Details` (add/edit/delete users), `Account Security Profile`, `Role-Based Access Control (RBAC) Permissions Matrix`, `SSO Access & User Session Audit Logs`, `Administrative Security & Compliance Audit Log`, `Authentication & SSO Integration`, and `Ingest API Keys & Telemetry Gateway Credentials`.
- **Audit (`audit` → `AdminManagement.jsx` / audit tab):**
  - Immutable WAL audit trail and dual-signature governance records.
- **Agents (`agents` → `FleetExplorerView.jsx`):**
  - Agent fleet health, dynamic config delivery, and version drift.
- **Platform Health (`platform_health` → `PlatformHealthView.jsx`):**
  - Sentinel's own health: ingest pipeline throughput, ClickHouse lag/rejected batches, circuit-breaker states, leader node status, and `Background SRE Daemons & Periodic Jobs` table (`RUNNING`/`OK`/`FAILED`/`DISABLED`/`NOT RUN`).
- **Configuration (`configuration` → `ConfigurationView.jsx` + `PreflightCheckView.jsx`):**
  - Effective YAML configuration viewer with automatic secret masking + endpoint preflight reachability checker.
- **Change Windows (`change_windows` → `ChangeWindowsView.jsx`):**
  - Create, list, and close approved maintenance/change windows (`title`, `productId`, `host`, `startTime`, `endTime`, `description`) that suppress alerts.
- **Security (`security` → `SecurityView.jsx`):**
  - 4 `StatTile`s (`Hosts Scanned`, `Critical`, `High`, `EOL Components`) + 3 `DataTable`s (`By Product`, `By Host`, `Latest Critical & High Findings` with CVE, CVSS, package, and remediation).

### 5.6 Console (`console` → `ConsoleView.jsx`, real data only, 6 top tabs + app drill-down)
1. **Overview (`OverviewScreen.jsx`):** `Kpis`, `Delivery path` (commit-to-prod hop p95), grouped application tiles (clickable to drill into `AppDetailScreen`), `Builds per hour` (24h), `Queue wait p95 (minutes)` `LineChart`, `Region health`, and `Open alerts` table.
2. **App Detail (`AppDetailScreen.jsx`):** `Kpis`, `Metrics received` (latest + sparkline `Trend`), `Hosts` (manifest vs live agent), `Endpoints`, `Open alerts`, and `Certificates and licences`.
3. **Jenkins (`JenkinsScreen.jsx`):** `Kpis`, `Controllers` (executors, queue, JVM heap, build success %), `Build clusters (Kubernetes)` (pods, pending, pod start/image pull p95, node CPU %), `Static agents` / `Ubuntu static agents` / `Windows static agents`, `Jump servers`, and `Longest-waiting queue items`.
4. **Geo replication (`GeoScreen.jsx`):** Regional node panels (CPU, heap, p95), `Replication links` (Artifactory/Bitbucket lag, WAN utilisation), `Artifactory replication lag (minutes)` chart, and `Repositories` table.
5. **Compliance (`ComplianceScreen.jsx`):** `Kpis`, `Upcoming expiries`, `Licence usage`, `Controller configuration drift`, `Versions and support`, and `Disaster recovery readiness` (backup status, restore test age, RPO/RTO target vs measured).
6. **Dependencies (`DependenciesScreen.jsx`):** `Kpis`, `Synthetic probes` (pass/slow/fail last 12 runs per region), `Dependencies by application`, `Network paths` (RTT, loss, throughput), and `EMEA <-> APAC WAN` `LineChart`.
7. **SLO reports (`ReportsScreen.jsx`):** Executive `Summary`, `Kpis`, `Service level objectives` (budget left, burn rate), `30-day availability` heatmap, `Delivery performance (DORA)` with 6-month `Trend`, `Incident root causes`, and `Capacity outlook`.

### 5.7 Demo (`demo` → `DemoView.jsx`, 18 isolated sample-data tabs)
`Scorecard`, `Problems`, `Alerts`, `Products`, `AVI`, `Databases`, `Kubernetes`, `Hosts`, `Topology`, `Evidence Pack`, `Dashboards`, `Correlation`, `Console overview`, `Jenkins`, `Geo replication`, `Compliance`, `Dependencies`, and `SLO reports` — strictly backed by `/api/demo/*` fixtures (`backend/demo/fixtures/`).

---

## 6. Workspace Wiring, Config & Commands

- **Workspace Packages (`@sentinel/*`):** `analysis` (`ai_analysis`), `api` (`backend`), `collector` (`metrics_collection`), `config` (`backend/config`), `database`, `logger`, `remediation`, `inventory`, `correlation`, `synthetics`, `security`, `sentinelql` (`analytics/sentinelql`), `shared-constants` (`shared`). Wired via symlinks (`npm run setup`).
- **YAML-First Config (`config/`):** `global.yaml`, `apps/*.yaml` (17 tool manifests + `_TEMPLATE.yaml`), `infra/*.yaml` (`avi`, `docker`, `k8s`, `nfs`, `sso-eldap`, `unix`, `windows`), `alerts/rules.yaml`, `slos.yaml`, `telemetry.yaml`, `correlation.yaml`, `cyberark.yaml`, `ui.yaml`.
- **Key Commands:**
  - `npm install` / `npm run launch` (dev bootstrap+build+start) / `npm run serve` (prod start with bundle verification)
  - `npm run dev` (backend :3001 + Vite HMR :5173)
  - `npm test` (97 sequential Node tests) / `npm run lint` (`lint:constants`, `lint:random`, `lint:samples`, `lint:demo`, `lint:unreferenced`, `oxlint`)
  - `npm run config:check` / `npm run preflight` / `npm run readiness` / `npm run verify:dist`
  - `npm run migrate` (PostgreSQL) / `npm run clickhouse:migrate` (ClickHouse)
