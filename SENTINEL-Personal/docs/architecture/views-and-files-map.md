# SENTINEL views: what each one shows and which code drives it

One line per view. Paths: frontend under `frontend/src/`, backend under `backend/sentinel/`.
Every view is opened from the sidebar (`shell/nav.ts`) and routed in `App.tsx` (`ViewRouter`).
Shared tiles live in `shared/`: `StatTile`/`Tile` (number tiles), `TimeSeries` (uPlot line chart),
`DataTable`, `CapacityBar`, `Donut`, `AiPanel`. Data fetching: `shared/useApi.ts` (`useApi`), `api/client.ts` (`apiFetch`), `api/queryClient.ts`.

How to read a row: **Route** – what it shows. *Frontend:* file → component (tiles). *Backend:* `api/file.py` → handler for the HTTP call.

## Overview

- **`/home`** – Estate command centre: 4 totals tiles, golden-path quick links, SPOF risks, app health grid, "Abnormal now" and "At risk" lists. *Frontend:* `views/home/HomeView.tsx` → `HomeView`, `RisksTile` (StatTile ×4, Tile). *Backend:* `api/estate.py` → `get_estate` (GET /api/estate); `api/app_map.py` → `get_estate_graph` (GET /api/estate/graph); `api/anomalies.py` → `list_anomalies`; `api/risks.py` → `get_risks`.
- **`/estate`** – Estate dependency map (`?mode=map`, default) and app × shared matrix (`?mode=matrix`), grouped by category & kind, worst-first, region filter (`?region=`), SPOF blast-radius panel. *Frontend:* `views/estate/EstateView.tsx` → `EstateView` (`Freshness`). *Backend:* `api/app_map.py` → `get_estate_graph` (GET /api/estate/graph).
- **`/console-overview`** – Platform-wide console overview: KPIs, delivery chain, hero throughput chart, regional health `CellGrid`. *Frontend:* `views/console-overview/ConsoleOverviewView.tsx` → `ConsoleOverviewView`. *Backend:* `api/infra.py` → `infra_console_overview`.
- **`/dependencies`** – App → shared infrastructure edges and single-point risks. *Frontend:* `views/dependencies/DependenciesView.tsx` → `DependenciesView`. *Backend:* `api/estate.py` → `get_estate_map`; `api/risks.py` → `get_risks`.
- **`/impact`** – Dependency map of a problem's blast radius (apps, hosts, Avi, NAS) with AI summary. *Frontend:* `views/impact/ImpactView.tsx` → `ImpactView` (Topology, AiPanel). *Backend:* `api/problems.py` → `list_problems`; `api/topology.py` → `get_topology`.
- **`/correlation`** – Per-app correlation & root-cause analysis: worst-first app tabs, embedded `MapCanvas` + linked apps, open problems/alerts, timeline, candidates, verdict. *Frontend:* `views/correlation/CorrelationByAppView.tsx` → `CorrelationByAppView` (`MapCanvas`, `VerdictPanel`, `Freshness`); problem-detail `CorrelationView.tsx`. *Backend:* `api/correlation.py` → `get_correlation_by_app` (GET /api/correlation/by-app/{app}), `get_correlation`; `api/app_map.py` → `get_app_map` (GET /api/apps/{app}/map); engine `correlate/engine.py`.

## Respond

- **`/problems`** – Open and resolved problems with evidence and PIR export. *Frontend:* `views/problems/ProblemsView.tsx` → `ProblemsView` (DataTable). *Backend:* `api/problems.py` → `list_problems`, `get_evidence`, `export_problem_pir`.
- **`/alerts`** – Firing alerts inbox (with **Ack as noise** / `noise` flag), today's on-call, rota upload, Dynatrace problems. *Frontend:* `views/alerts/AlertsView.tsx` → `AlertsView`, `RotaSyncLine`, `DynatraceProblems` (DataTable ×2). *Backend:* `api/inbox.py` → `list_inbox`, `ack_alert` (`?noise=true`), `mark_noise`, `get_current_oncall`; `api/dynatrace.py` → `get_problems`.
- **`/approvals`** – Two-person approval queue for fix actions. *Frontend:* `views/approvals/ApprovalsView.tsx` → `ApprovalsView`, `RequestSummary`. *Backend:* `api/approvals.py` → `list_requests`, `apply_approve`, `apply_reject`. Slack/Teams buttons reach the same code through `api/chatops.py` → `chatops_callback` (setup: `pre-req/06-chatops/README.md`).
- **`/fix-actions`** – Catalogue of approved fix actions; request and run them. *Frontend:* `views/fix-actions/FixActionsView.tsx` → `FixActionsView` (DataTable ×2). *Backend:* `api/actions.py` → `list_action_catalogue`, `get_run`.
- **`/incidents`** – History of past problems and similar-incident lookup. *Frontend:* `views/incidents/IncidentsView.tsx` → `IncidentsView`, `SimilarIncidents.tsx` (DataTable, AiPanel). *Backend:* `api/history.py` → `list_history`; `api/problems.py` → `get_similar`.
- **`/issues`** – Open Jira and GitHub issues per app. *Frontend:* `views/issues/IssuesView.tsx` → `IssuesView`, `AppIssues`, `IssuesTable` (StatTile ×6, DataTable ×2). *Backend:* `api/issues.py` → `get_issues`.
- **`/ask`** – Ask SENTINEL (internal AI) about the estate. *Frontend:* `views/ask/AskView.tsx` → `AskView`. *Backend:* `api/ask.py` → `post_ask`.

## Observe

- **`/infra-health`** – Linux, Windows and other infra in one place: OS fleet tiles with CPU/mem/disk trend graphs, worst hosts, DB/K8s/Avi/NAS cards; every tile opens its deep page. *Frontend:* `views/infra/InfraHealthView.tsx` → `InfraHealthView` (StatTile, TimeSeries, DataTable). *Backend:* `api/infra.py` → `infra_overview` (GET /api/infra/overview).
- **`/apps`** – All apps with status, owners and health. *Frontend:* `views/apps/AppsList.tsx` → `AppsList` (DataTable). *Backend:* `api/apps.py` → `list_apps`.
- **`/apps/:app`** – One app: golden signals graph, node groups, key signals, components, and full-stack dependency map (`?tab=map` with time-travel `at=now|1h|6h|24h`, runbook link, and CHG/MAINT badges). *Frontend:* `views/apps/AppPage.tsx` → `AppPage`, `views/apps/AppMapTab.tsx` → `AppMapTab` (`MapCanvas`, `Tile`, `TimeSeries`, `DataTable ×2`); Jenkins extras `views/apps/JenkinsOps.tsx`. *Backend:* `api/apps.py` → `get_app`, `get_app_key_signals`, `get_app_group`; `api/app_map.py` → `get_app_map` (GET /api/apps/{app}/map); `api/jenkins_ops.py` → `get_jenkins_ops`; `api/ai_usage.py` → `get_ai_usage` (GET /api/apps/{app_id}/ai-usage).
- **`/catalog`** – All apps and components in one sortable list: status, kind, app filter, search, problems per component; each row opens its component page. *Frontend:* `views/catalog/CatalogView.tsx` → `CatalogView` (StatTile, DataTable, CellGrid). *Backend:* `api/infra.py` → `infra_catalog` (GET /api/infra/catalog); `api/problems.py` → `list_problems`.
- **`/hosts`** – Every server: KPI tiles (Down / Silent / Running hot open a filtered list), Linux/Windows chips, CPU/memory/disk bars per host. *Frontend:* `views/hosts/HostsList.tsx` → `HostsList` (StatTile ×6, CapacityBar, DataTable). *Backend:* `api/hosts.py` → `list_hosts` (`_all_host_rows`).
- **`/hosts/:host`** – One server: KPI tiles (CPU, memory, fullest disk, network, OS), CPU/memory/disk graph over the time range, per-core CPU strip, disks, logs, changes. *Frontend:* `views/hosts/HostPage.tsx` → `HostPage` (StatTile ×5, TimeSeries, Tile, CapacityBar). *Backend:* `api/hosts.py` → `get_host`, `get_host_processes`; graph from `api/metrics_explorer.py` → `query_metrics`.
- **`/databases`** – PostgreSQL instances: connections, cache hit, locks, lag, backup age. *Frontend:* `views/databases/DatabasesView.tsx` → `DatabasesView` (DataTable). *Backend:* `api/databases.py` → `list_databases`.
- **`/databases/:id`** – One database: graphs and top queries. *Frontend:* `views/databases/DatabasePage.tsx` → `DatabasePage`, `DatabaseDetail` (TimeSeries ×3, DataTable ×2). *Backend:* `api/databases.py` → `get_database`, `get_database_queries`.
- **`/kubernetes`** – Clusters with node and pod health. *Frontend:* `views/kubernetes/KubernetesView.tsx` → `KubernetesView` (DataTable). *Backend:* `api/kubernetes.py` → `list_clusters`.
- **`/kubernetes/:cluster[/:ns[/:workload]]`** – Drill-down to cluster, namespace, workload (with CPU/mem graphs). *Frontend:* `views/kubernetes/ClusterPage.tsx`, `NamespacePage.tsx`, `WorkloadPage.tsx`. *Backend:* `api/kubernetes.py` → `get_cluster_detail`, `get_namespace_detail`, `get_workload_detail`; `api/metrics_explorer.py` → `query_metrics`.
- **`/network-edge`** – Avi virtual services, pool members up/total, VIP vs localhost latency. *Frontend:* `views/network-edge/NetworkEdgeView.tsx` → `NetworkEdgeView` (DataTable). *Backend:* `api/avi_nas.py` → `get_avi_nas`.
- **`/storage`** – NAS shares: used %, latency, days until full. *Frontend:* `views/storage/StorageView.tsx` → `StorageView` (CapacityBar, DataTable). *Backend:* `api/avi_nas.py` → `get_avi_nas`.
- **`/health-checks`** – URL checks, custom checks, 24h availability, synthetic journeys. *Frontend:* `views/health-checks/HealthChecksView.tsx` → `HealthChecksView` (DataTable ×2). *Backend:* `api/checks.py` → `list_checks`; `api/journeys.py` → `get_journeys`.

## Investigate

- **`/logs`** – Log search with volume histogram, facets, patterns and live tail. *Frontend:* `views/logs/LogsView.tsx` → `LogsView`. *Backend:* `api/logs.py` → `search_logs`, `log_volume`, `log_facets`, `tail_logs`, `list_log_patterns`.
- **`/anomalies`** – Automatic anomalies (logs, slowness, resources) with Explain. *Frontend:* `views/anomalies/AnomaliesView.tsx` → `AnomaliesView` (StatTile, DataTable). *Backend:* `api/anomalies.py` → `list_anomalies`, `explain_anomaly`.
- **`/services`** – Traced service map and per-service stats. *Frontend:* `views/traces/ServicesView.tsx` → `ServiceMap`, `ServicePanel` (Tile ×3, DataTable ×2). *Backend:* `api/traces.py` → `list_services`, `get_service`.
- **`/traces`** – Trace search and span waterfall. *Frontend:* `views/traces/TracesView.tsx` → `TracesView`, `Waterfall`, `TraceTile`. *Backend:* `api/traces.py` → `list_traces`, `get_trace`.
- **`/metrics`** – MetricsQL explorer with autocomplete, chart or table. *Frontend:* `views/metrics/MetricsView.tsx` → `MetricsView` (TimeSeries, DataTable). *Backend:* `api/metrics_explorer.py` → `metric_names`, `query_metrics`.
- **`/dashboards`, `/dashboards/:id`** – Saved metric dashboards (list, then a grid of panels). *Frontend:* `views/dashboards/DashboardsView.tsx` → `DashboardsView`; `DashboardPage.tsx` → `DashboardPage`, `PanelCard` (StatTile, TimeSeries). *Backend:* `api/dashboards.py` → `list_dashboards`; `api/metrics_explorer.py` → `query_metrics`.

## Plan & prevent

- **`/changes`** – ServiceNow changes and host file changes, with before/after impact. *Frontend:* `views/changes/ChangesView.tsx` → `ChangesView` (DataTable). *Backend:* `api/changes.py` → `list_changes`, `get_change_impact`.
- **`/maintenance`** – Maintenance windows that mute paging. *Frontend:* `views/maintenance/MaintenanceView.tsx` → `MaintenanceView`. *Backend:* `api/maintenance.py` → `list_windows`.
- **`/capacity`** – Resource trends and days-until-full. *Frontend:* `views/capacity/CapacityView.tsx` → `CapacityView` (DataTable). *Backend:* `api/capacity.py` → `get_capacity`.
- **`/licences`** – Licence seats/expiry and TLS certificate expiry. *Frontend:* `views/licences/LicencesView.tsx` → `LicencesView` (DataTable ×2). *Backend:* `api/licences.py` → `get_licences`.
- **`/versions`** – OS/agent/app versions, compliance donut, drift. *Frontend:* `views/versions/VersionsView.tsx` → `VersionsView`, `Section` (Donut, DataTable ×5). *Backend:* `api/versions.py` → `get_versions`.
- **`/security`** – CVE findings ranked by reachability, EOL software, and Per-app posture tab (`/security?tab=posture`; `/compliance` redirects here). *Frontend:* `views/security/SecurityView.tsx` → `SecurityView`. *Backend:* `api/security.py` → `get_security_overview`.

## Report

- **`/management`** – 30-day summary: incidents, changes, availability, MTTR per app. *Frontend:* `views/management/ManagementView.tsx` → `ManagementView`, `MissedPanel`. *Backend:* `api/management.py` → `get_management`, `get_missed`.
- **`/leadership`** – Leadership view for our DevOps tools (menu Report > Leadership). Tab **Summary**: apps meeting SLO, P1/P2 on our tools (ServiceNow), MTTA/MTTR, **Alert precision** (`precision_pct`, `noise_alerts`, `duplicate_pct`), where problems started (our tools / shared infra / a change), change failure rate, DR and restore tests (`inventory/dr-tests.yaml`), CVEs past patch SLA, certificates and licences expiring in 30 days, top risks with owner team. Tab **Shared infra: not ours, affects us** (`/leadership?tab=shared`): every `shared.yaml` item with owner team, access level (L0/L1), how it is watched, status now, and for 30 days / 90 days / 12 months the incidents it caused to our tools (count, P1, minutes lost, tools hit) plus the incident log (our INC, owner INC, found by). *Frontend:* `views/leadership/LeadershipView.tsx` → `LeadershipView`, `LeadershipSummary.tsx`, `SharedInfraPanel.tsx`, `types.ts`. *Backend:* `api/leadership.py` → `get_leadership`, `leadership_report`; `api/shared_infra.py` → `get_shared_infra`, `shared_infra_report`, `servicenow_client`; `sharedinfra.py` → `attribute`, `summarise`; `drtests.py` → `load_dr_tests`, `dr_status`.
- **`/excel-dashboards`** – Charts (`line`, `bar`, `pie`, `donut`, `stat`, `table`) from each app's `.xlsx` or `.csv` file (streamed upload, Parquet columnar cache, optional external `config/excel-charts.yaml`). *Frontend:* `views/excel-dashboards/ExcelDashboardsView.tsx`, `ChartCard.tsx`. *Backend:* `api/excel_dash.py` → `list_excel_dashboards`, `upload_excel_dashboard`, `get_excel_dashboard_status`, `get_excel_dashboard`; `exceldash/reader.py`; settings `excel_max_upload_mb`, `excel_max_rows`, `excel_max_sheets`, `excel_max_charts`.
- **`/slos`** – SLO attainment, error budget, burn rate. *Frontend:* `views/slos/SlosView.tsx` → `SlosView`. *Backend:* `api/slos.py` → `list_slos`.
- **`/reports`** – Scheduled e-mail reports and preview. *Frontend:* `views/reports/ReportsView.tsx` → `ReportsView`. *Backend:* `api/reports.py` → `list_reports`, `preview_report`.
- **`/scorecard`** – Per-product scorecard: healthy components %, p95 latency delta, change points, open CVEs, dominant cause layer. *Frontend:* `views/scorecard/ScorecardView.tsx` → `ScorecardView`. *Backend:* `api/scorecard.py` → `get_scorecard`.
- **`/status`** – Status page per app. *Frontend:* `views/status/StatusView.tsx` → `StatusView`. *Backend:* `api/status_page.py` → `get_status_page`.

## Administer

- **`/inventory`** – App YAML and hosts files, reload, drift, discovered hosts. *Frontend:* `views/inventory/InventoryView.tsx` (`DriftPanel`, `DiscoveredPanel`). *Backend:* `api/inventory_view.py` → `list_inventory_files`, `get_inventory_file`; `api/inventory.py` → `get_drift`.
- **`/collectors`** – Agent fleet: versions, config drift, last seen. *Frontend:* `views/collectors/CollectorsView.tsx` (StatTile, DataTable). *Backend:* `api/fleet.py` → `get_fleet`.
- **`/readiness`** – Which data sources send data, and how to fix the ones that don't. *Frontend:* `views/readiness/ReadinessView.tsx`. *Backend:* `api/readiness.py` → `get_readiness`.
- **`/platform-health`** – SENTINEL's own stores, jobs, doctor, series budget. *Frontend:* `views/platform-health/PlatformHealthView.tsx` (DataTable ×3). *Backend:* `api/platform.py` → `get_platform`, `get_doctor`, `get_series_budget`, `get_collectors`.
- **`/alert-rules`** – Alert rules list. *Frontend:* `views/alert-rules/AlertRulesView.tsx`. *Backend:* `api/alerts.py` → `list_rules`.
- **`/access-audit`** – Who am I, the audit trail (with inline `before → after` field diffs via `auditDiff.ts`), and the **Usage** tab (per-user view hit counts, migration `0029_view_usage`). *Frontend:* `views/access-audit/AccessAuditView.tsx`, `auditDiff.ts`. *Backend:* `api/audit.py` → `get_audit`, `record_view`, `get_usage`; `api/auth.py` → `me`.
- **`/features`** – On/off switches for apps, collectors, views, rules. *Frontend:* `views/settings/FeaturesView.tsx` → `FeaturesView`, `SwitchRow`. *Backend:* `api/switches.py` → `get_switches_tree`.
- **`/settings`** – Config summary, preflight, correlation/anomaly tuning, log rules & field test. *Frontend:* `views/settings/SettingsView.tsx` (`TuningPanel`). *Backend:* `api/settings.py` → `get_settings`; `api/correlation.py` → `get_tuning`; `api/anomalies.py` → `get_tuning`; `api/logs.py` → `list_rules`, `test_field`.

## Where demo data comes from

When the header switch is on **DEMO** (`stg_demo`), the same endpoints answer from sample data:
metrics from `demo/metrics.py` (`DemoMetricsClient`, shapes from `demo/catalog.py`), logs from
`demo/logs.py`, traces from `demo/traces.py`, PostgreSQL rows from `demo/seed.py`. The sample values
are listed in `demo/sample-metrics-snapshot.json` (repo root `demo/`). See `demo/README.md`.

<!-- claude-docs-sync-1220 -->
## Files added or renamed in the 20 Dec ship rounds

| Area | Files |
| --- | --- |
| Shared UI | `shared/time.ts` (time zone from `/api/bootstrap`), `shared/labels.ts`, `shared/glossary.ts` + `shared/Term.tsx` (tooltips), `shared/useRole.ts` (hide operator buttons for viewers), `shared/keepQuery.ts` (old links keep their query), `shared/columnPrefs.ts` (column chooser) |
| Audit view | `views/access-audit/auditDiff.ts` (before/after change list) |
| APIs | `api/network_paths.py`, `api/renewals.py`, `api/ingest_events.py` (were `api/plan19.py`), `api/platform.py` (self-SLOs, ingest gateway), `api/cache.py` (cache clearing after writes), `api/errors.py` |
| Back end | `selfslo.py`, `ratelimit.py`, `jobs/credential_jobs.py`, `actions/verify.py`, `inventory/paths.py`, `predict/model_state.py`, `renewals.py`, `event_intake.py` |
| Server page | `api/hosts.py` uses `health/host_pct.py` filters (no pseudo file systems) |
