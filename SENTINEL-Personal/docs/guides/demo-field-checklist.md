# Demo (`stg_demo`) Field Checklist

All views below are populated when `SENTINEL_DEMO_ENV=true`, `sentinel demo seed --reset` has been run (metrics are back-filled by the demo feed itself, `SENTINEL_DEMO_BACKFILL_DAYS`, default 30), and the `DEMO` (`stg_demo`) environment is selected.

| View ID | Route | Demo Data Source | Key Tiles / Fields Populated |
| --- | --- | --- | --- |
| `home` | `/` | `sentinel_component_status`, `problems`, `approvals`, `oncall` | Estate health summary, active problems (`demo-prb-nas`, `demo-prb-change`), pending approvals (`demo-req-1..2`), on-call card |
| `estate` | `/estate` | `inventory-demo/`, `sentinel_component_status` | 10 `demo-*` apps with RAG status, component counts |
| `topology` | `/topology` | `inventory-demo/correlation.yaml`, `discovered_links` | App-to-shared/host/Avi/NAS graph (8 discovered links: Avi pool members, a probe NAS mount, one stale link) |
| `apps` | `/apps` | `inventory-demo/apps/*.yaml`, pack signals | 10 `demo-*` apps, health, group online counts, pack metrics |
| `jenkins` | `/jenkins` | `demo-jenkins` pack signals, `sentinel_group_members` | Queue length, busy executors, build failure rate, 3 controllers |
| `hosts` | `/hosts` | `inventory-demo/hosts/*.ini`, `system_*` metrics | 120 `demo-*` hosts (`198.51.100.1-120`), CPU/mem/disk/network |
| `databases` | `/databases` | `postgresql_*`, `db_*` metrics | Backends, cache hit ratio, locks, size, replication lag, backup age |
| `kubernetes` | `/kubernetes` | `kube_*`, `k8s_volume_used_ratio` | Demo cluster nodes, Running/Pending pods, PVC usage, restarts |
| `avi-nas` | `/avi-nas` | `avi_*`, `nas_*`, `sentinel_probe_*` | Virtual services, pool members, VIP vs localhost ms, NAS shares & days-until-full |
| `checks` | `/checks` | `url_up`, `url_response_ms`, `sentinel_component_status` | URL checks, latency, 24h availability |
| `platform` | `/platform` | `sentinel_job_*`, `poller_breaker_open`, `backup_ok` | Background job durations/failures, breaker state, backup status |
| `fleet` | `/fleet` | `otelcol_process_uptime`, `sentinel_probe_up`, `AgentRow` | 115 agents (5 silent, 1 never reported, 2 version drift) |
| `capacity` | `/capacity` | `disk_used_pct`, `mem_used_pct`, `cpu_used_pct`, `nas_used_pct` | 14d trend & days-until-full forecast |
| `problems` | `/problems` | `ProblemRow` (`demo-prb-*` from the correlate engine, `demo-prob-3..6` history) | 2 open (shared NAS with at-risk app, Bitbucket change), 7 resolved with verdicts |
| `inbox` | `/inbox` | `ProblemRow`, `RequestRow`, `AlertEventRow` | Open items aggregated into operator inbox |
| `approvals` | `/approvals` | `RequestRow` (`demo-req-1..4`), `ActionRunRow` (`demo-run-1..3`) | Pending, approved, rejected requests + action run history |
| `changes` | `/changes` | `ChangeRow` (`DEMO-CHG-001..010`), `DEMO-CHG-101..106` (correlation), `HostChangeRow` (`demo-hc-1..4`, `demo-hc-101`) | Scheduled & closed ServiceNow changes + host file changes |
| `maintenance` | `/maintenance` | `MaintenanceWindowRow` (`demo-mw-past/active/future`) | Past, active, and upcoming maintenance windows |
| `security` | `/security` | `CveFindingRow` (`demo-cve-1..5`) | CRITICAL/HIGH/MEDIUM/LOW CVE findings & app breakdown |
| `versions` | `/versions` | `PackFactRow` (`kind="version"`) | Expected vs actual component versions with drift flag |
| `licences` | `/licences` | `PackFactRow` (`kind="licence"`, one per product app), `url_cert_days_left` (every demo URL), `cert_expiry_days` | 8 product licences (seats, days left; TeamCity 5 days, Jenkins 12) and 14 TLS certificates (SonarQube 6 days critical) |
| `management` | `/management` | `inventory-demo/apps/*.yaml`, `PackFactRow` | App inventory, owners, pack facts |
| `slos` | `/slos` | `inventory-demo/apps/*.yaml`, `sentinel_component_status` | SLO targets, 24h attainment, error budget |
| `dashboards` | `/dashboards` | `DashboardRow` (`demo-dash-1..2`) | Custom metric dashboards |
| `metrics` | `/metrics` | demo metrics | Example query buttons (only for metrics present), e.g. CPU by app, Jenkins build queue |
| `anomalies` | `/anomalies` | `AnomalyRow` (`demo-anom-1..8`) | 6 open (slowness, resource, logs, errors; low/medium/high), 2 closed (status All); "What changed?" works. The worker never closes or alerts on demo rows |
| `excel-dashboards` | `/excel-dashboards` | `excel-dashboards-demo/*.xlsx` | `demo-jenkins.xlsx`, `demo-artifactory.xlsx` |
| `alerts` | `/alerts` | `AlertRuleRow` (`demo-rule-1..3`), `AlertEventRow`, `OncallRotaRow` | Alert rules, firing/resolved events, 14-day on-call rota |
| `reports` | `/reports` | `ReportScheduleRow` (`demo-rep-1`) | Scheduled report definitions |
| `audit` | `/audit` | `AuditEvent` (`actor="demo-seed"`) | 20 demo audit trail events |
| `logs` | `/logs` | `DemoLogStore` (`sentinel/demo/logs.py`) | Deterministic realistic log lines & pattern counts for `demo-*` apps |
| `incidents` | `/incidents` | `IncidentRow` / `RequestRow` | Demo incident records |
| `correlation` | `/correlation` | `ProblemRow` `demo-prb-*`, alerts, changes, host changes, dependency map | Chain in 4 layers with root/affected/suspect/at-risk, ranked candidates with reasons, timeline (alerts, changes with likely trigger, host file change), blast radius. Pick each of the 6 `demo-prb-*` problems: shared NAS (storage), Bitbucket change, Avi VIP (edge), shared VM (host, verdict rejected with real root `demo-sonarqube/app`), LDAP (7 alerts folded, 3 apps), Kubernetes FailedMount on the shared filer. "Was the root right?" saves a verdict and the real root. **At risk** tab: planned change DEMO-CHG-103 on the shared NAS with its apps, single points of failure (a VIP with one pool member, servers carrying 3+ apps) |
| `inventory` | `/inventory` | dependency map, `discovered_links`, `AgentRow` | Discovered panel (probe connections, k8s volume mounts, trace calls). Drift panel: Bitbucket → Artifactory undeclared dependency, unknown peer 198.51.100.77, Avi member not in inventory, member of another app, VS with no members, stale link, silent and never-reported agents, auto-shared VIP and VM. `agent_unknown_host` is not shown in stg_demo, by design (it only applies to the install's default environment) |
| `impact` | `/impact` | `inventory-demo/correlation.yaml`, `discovered_links` | Blast radius graph from shared infra & hosts |
| `insights` | `/insights` | `BaselineRow`, `LogPatternRow` | Anomaly baselines & log pattern spikes |
| `collectors` | `/collectors` | `AgentRow` | Collector versions & config hashes |
| `access-audit` | `/access-audit` | `AuditEvent` | Access & action audit records |
| `approvals-audit` | `/approvals` | `RequestRow` | Approval audit records |
| `features` | `/features` | `settings` / `views_off` | Feature flags & UI phase |
| `settings` | `/settings` | `settings` | System settings & `stg_demo` status |
| `readiness` | `/readiness` | `/api/readiness` (sources, states, fixes) | Every data source with its state (ok, no data, not configured, secret missing, off) and the fix; red dot in the sidebar when a source the visible views need is not ok |
| `home` (At risk tile) | `/` | `/api/risks` | "What may break next": top 5 risks, link to Correlation > At risk |
| `settings` (Correlation tuning) | `/settings` | `/api/correlation/tuning` | 27 demo verdicts (`demo-prb-hist-*`): right/wrong per kind of evidence, suggested weights, YAML to paste, real roots missed most |
| `management` (Missed by SENTINEL) | `/management` | `MissedDetectionRow` (`DEMO-INC-201..203`) | ServiceNow incidents with no SENTINEL problem within 30 minutes |
| `services` | `/services` | `DemoTraceStore` (`sentinel/demo/traces.py`) | 3 traced services (Jenkins controller, Artifactory, Bitbucket) with calls/min, errors, p95; service map incl. PostgreSQL and LDAP; operations per service |
| `traces` | `/traces` | `DemoTraceStore` | Trace list (errors only filter), waterfall per trace with span details |
| `apps` (Transactions tab) | `/apps/demo-jenkins` | `/api/services` | The app's traced services and what they call |
| `issues` (Open issues) | `/issues` | `IssueRow` (`demo-*`, `sentinel/demo/issues_seed.py`) | 15 Jira/GitHub issues on 4 apps, counts per app, filters, one failed GitHub read (HTTP 401) |
| `apps` (Issues tab) | `/apps/demo-jenkins` | `/api/issues?app=` | The app's open Jira and GitHub issues |
| `versions` (OS donut) | `/versions` | `PackFactRow` kind `host_os` | Server OS donut (Windows Server 2022/2019/2016, RHEL 9/8/7), servers that differ from their group, end of support |
