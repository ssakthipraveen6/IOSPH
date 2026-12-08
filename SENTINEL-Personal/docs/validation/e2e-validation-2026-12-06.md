# SENTINEL end-to-end validation, 6 Dec 2026

Read-only validation of the local SENTINEL-Personal folder (snapshot taken 15:22 UTC). No code was changed and no git was run.

> **Update 19:05 UTC: fix round done.** Praveen asked Claude to fix the blocker, #2 to #6, M1 to M6 and the Artifactory licence date. All are fixed in SENTINEL-Personal (34 files, no git) and re-checked on the same real rig. The rig also turned up 4 more bugs, fixed in the same round (F1 to F4). See [Fix round](#fix-round-6-dec-1830-1905-utc) at the end.
>
> **Update 2026-12-09:** All remaining open items (**#8 to #16, #18, #19, and M7**) plus `Task 13` schedule/dashboard duplicate checks are now implemented and unit-tested (`tests/jobs/test_e2e_open_items.py`).

## How it was run

| Piece | What was used |
|---|---|
| Database | Real PostgreSQL 16, `alembic upgrade head` |
| Logs | Real ClickHouse 24.8 with a one-node `sentinel` cluster, embedded Keeper and the users from `pre-req/03-clickhouse-rhel/users.d/sentinel.xml.tmpl` (`sentinel_ro` read-only, `sentinel_rw` writer) |
| Ingest | Real OpenTelemetry Collector 0.160.0 (the pinned version) running the gateway config made by `sentinel render-gateway`, and a host agent made by `sentinel render-agent` for `bb-emea-01` |
| Upstream tools | Fake Bitbucket, Jenkins, Artifactory, SonarQube, ServiceNow (Table API), Slack webhook, SMTP server |
| SENTINEL | Real API (`sentinel.serve`) and worker (`sentinel.worker`) on an inventory copy with 4 apps pointed at the fakes |
| Metrics | First pass: a PromQL stub. Second pass (16:40-17:00 UTC): real VictoriaMetrics fed by the real agent (host metrics of the test VM as `bb-emea-01`) plus 7 days of backfilled history for `bb-emea-02..15` shaped like the agent's series. |

Baseline on the snapshot: backend 674 passed / 2 skipped, vitest 136 passed, tsc clean, eslint 0 errors, build OK.

## What passed

| Flow | Result |
|---|---|
| Gateway config | Valid for the real collector. Bearer token enforced (401 without it). Secrets in log text redacted (`password=…`, `Bearer …`). Creates `sentinel.otel_logs` ON CLUSTER as `sentinel_rw` with ReplicatedMergeTree. |
| Host agent → gateway → ClickHouse | App log file lines arrive with `sentinel.app`, `sentinel.component`, `sentinel.env`, `host.name`. INFO is filtered out at the agent, as designed. |
| Read user | `sentinel_ro` with the `readonly` profile works for every log query the API makes. |
| Pack polling | Bitbucket version 8.19.5, 42 repos, licence 11 days; Jenkins 2.479.3; Artifactory 7.98.9; SonarQube 10.7 stored as pack facts and shown in the UI. |
| ServiceNow | Change sync stored 3 changes; Changes page shows them. |
| Log patterns, file changes | Log patterns mined (6 "new pattern" anomalies). A `file_changed` event sent straight to the gateway became a host change row. |
| Fix action | Request → Slack approval card → signed Slack Approve (requester refused, unknown user refused and audited, bad or 10-minute-old signature 401) → run → Jenkins `buildWithParameters` → output and audit trail. |
| Alert chain | `bitbucket_api_down` and `bitbucket_url_down` fire after 180 s → Slack alert cards → correlate opens a problem (root bitbucket, confidence 0.7) → incident approval card → Slack approve (operator) + web approve (manager) → 2 linked ServiceNow incidents (internal + owner team, parent set) → Slack Acknowledge sets acknowledged_by → escalation e-mail after 30 min. |
| UI | All 54 pages and 4 detail pages load against live data. No crashes, no console errors, every page under 0.7 s. Only Services and Traces return 503, by design (no metrics or trace store). |
| API | 71 of 77 GET endpoints return 200 in under 1 s. The rest are expected (SSO off, required params, 503 for Services/Traces). |
| CLI | `setup-check`, `doctor`, `readiness`, `smoke` (all pass), `inventory check`, `ports`, `render-agent`, `render-gateway` all work. |

## What failed (needs fixing before staging)

| # | Severity | Problem | Where | Effect |
|---|---|---|---|---|
| 1 | Blocker | Migration id `0025_db_queries_and_saved_searches` is 34 characters; Alembic's `alembic_version.version_num` is VARCHAR(32). On PostgreSQL the whole `upgrade head` rolls back. | `backend/migrations/versions/0025_*.py` | A fresh STG/PROD install ends with **zero tables**; an existing DB cannot move past 0024. Rename the revision (and its `down_revision` users) to ≤32 chars, e.g. `0025_db_queries_saved_search`. SQLite tests never catch this. |
| 2 | High | Logs from servers in node groups are hidden. The agent stamps `sentinel.component = <app>/<group>` (e.g. `bitbucket/cluster-emea`), but the PROD/STG scope only lists components (`url`, `db`, `vip`, `nas`). | `envscope.py` scope + `api/logs.py` `components=` filter | On the Logs page, PROD showed only Artifactory; 1,577 Bitbucket, 266 Jenkins and 249 SonarQube PROD lines in the same hour were invisible. Add node-group ids to the scope. |
| 3 | High | `log_anomalies` job crashes every run: `can't compare offset-naive and offset-aware datetimes`. ClickHouse `counts()` returns naive times. | `jobs/predict_jobs.py:515`, `stores/logs.py` counts | Log error spikes, error-ratio spikes and log silence are never detected. Unit tests use timezone-aware fakes, so they pass. |
| 4 | High | Probe `file_changed` events are dropped by the agent. The probe sends them with no `severityNumber` (0), and the agent's `filter/minlevel` drops severity 0. | `probe/sentinel_probe/otlp.py` `build_logs_payload`, agent template | Config-drift detection ("recent change" in correlation, Host changes) never gets data from real hosts. |
| 5 | High | Many golden-signal metrics have no collector that produces them, so their tiles and the 155 built-in signal alerts stay empty forever. | packs `key_signals` | E.g. `bitbucket_git_clone_duration_ms`, `bitbucket_hosting_tickets_active`, `bitbucket_mirror_sync_lag_seconds`, `bitbucket_opensearch_up`, `bitbucket_active_users`, `artifactory_download_duration_ms`, `artifactory_http_5xx_rate`, `xray_scan_queue_length`, `sonarqube_ce_task_duration_ms`, `sonarqube_es_green`, `fortify_scan_*`, `github_actions_queue_length`, `nexusiq_eval_*`, `teamcity_build_failure_rate`, `pc_running_tests`, `argocd_repo_server_request_duration_ms`, `argo_workflows_queue_depth_count`, `jvm_memory_max_bytes`. Either add a JMX/Prometheus scrape per app to the gateway, or have the pollers write them, or mark them "needs exporter" on the Readiness page. |
| 6 | Medium | Internal-service "response time" signal queries `url_duration_ms`, but URL checks write `url_response_ms`. | `packs/internal_service` key_signals | Tile and alert always empty. |
| 7 | High | Artifactory licence date fails to parse: real `/api/system/license` returns `validThrough: "Jun 18, 2027"`. | `packs/artifactory` licence | Licence expiry never shown, and the whole poll is marked `error`, so a healthy Artifactory raised a critical `artifactory_api_down` alert. |
| 8 | Medium | Correlation only links ServiceNow changes that are already **closed**. A change still in Implement when the outage starts is ignored. | `correlate/engine.py` ~L213, ~L411 | CHG0040001 (Bitbucket upgrade, in progress, started 40 min before) was not named as the likely change. |
| 9 | Medium | `snow_ci` meaning is inconsistent. Docs and template say CI **names** (`CI-BITBUCKET`); the code queries `cmdb_ciIN…` and compares to `cmdb_ci` returned as **sys_id** (`sysparm_exclude_reference_link=true`). | `itsm/servicenow.py`, `_TEMPLATE.yaml`, readiness map | With names, change sync and change linking will likely match nothing. Pick one (sys_id, or query `cmdb_ci.name`) and document it. |
| 10 | Medium | Change sync is not windowed: it pages every change ever raised on ~90 CIs each 5 minutes (`changes()` ignores start/end). | `itsm/servicenow.py changes()` | Slow and heavy once there are years of changes. Add `sys_updated_on>…` or a start/end window. |
| 11 | Medium | Java stack traces are lost. The agent's file log receiver has no multi-line recombine, and continuation lines have no severity, so `filter/minlevel` drops them. | agent templates | Only the first line of each exception reaches SENTINEL. |
| 12 | Medium | App log files are not documented as a log source. Only `source: avi` is shown in `_TEMPLATE.yaml`; file paths are supported but undocumented, and no example app sets one. | `inventory-example/apps/_TEMPLATE.yaml` | With the shipped examples, agents collect only journald/Event Log WARN+, not the application logs. |
| 13 | Low | If VictoriaMetrics is unreachable, threshold rules read "no data" → firing alerts move to resolving and send "resolved" after the quiet period; any absence rule fires. | `alerts/engine.py:136-146` | False resolved notices during a store outage. |
| 14 | Low | Example fix action target `ops/clear-workspace` builds `/job/ops/clear-workspace/…`; a Jenkins job in a folder needs `/job/ops/job/clear-workspace/`. | `inventory-example/apps/jenkins.yaml`, `actions/executors.py` | 404 on a real Jenkins unless the target is written `ops/job/clear-workspace`. Document it or insert `/job/` between segments. |
| 15 | Low | `SENTINEL_INGEST_FALLBACKS=[]` renders `- []` in the agent's failover list, which the collector rejects. | agent templates | Only if someone empties the fallbacks. |
| 16 | Low | Agent site label is hard-coded `site: primary` for every host. | `collect/agent_config.py` | DR-site hosts are labelled primary. |
| 17 | Low | `db_query_stats` and `saved_searches` models are not imported in `migrations/env.py`, so `alembic check` wants to drop them. | `migrations/env.py` | Only bites if someone autogenerates a migration. |
| 18 | Low | Error text says "No VictoriaMetrics nodes configured" when nodes are configured but down. | `stores/metrics.py` | Misleading on the Services page and in worker logs. |
| 19 | Low | `opentelemetry-javaagent-2.27.0.jar` SHA in `deploy/versions.json` is still `FILL`. | `deploy/versions.json` | `build-bundle.ps1` cannot verify it. |


## Metrics run with real VictoriaMetrics (added 17:00 UTC)

What passed: agent host metrics reach VictoriaMetrics through the gateway with `host_name`, `sentinel_app`, `sentinel_component`, `sentinel_env` labels. Host page memory and disk are right (a disk backfilled to 91.5% shows 91.5%). Jenkins tiles (queue length 10, busy executors 95%, agents online) come from real pack metrics. Bitbucket taken down → `bitbucket_api_down` fired 3 min later on the real PromQL rule, with Slack card and incident approval card. UI sweep again: 54 pages, no crashes, slowest 0.9 s.

| # | Severity | Problem | Where | Effect |
|---|---|---|---|---|
| M1 | High | Host CPU reads **0%** on real hosts. The query is `100*(1-avg(rate(system_cpu_time…{state="idle"}[5m])))`, but collector 0.160 sends CPU time without a per-core `cpu` label, so the idle rate is the number of idle cores (3.89 on a 4-core VM). | `api/hosts.py` ~L127, `api/infra.py` ~L111 | Hosts list, Infrastructure health "CPU 0%", "Busiest host" chart all wrong. Use `system_cpu_utilization_ratio` (busy = not idle) or divide by `system_cpu_logical_count`. |
| M2 | High | Host status is taken from the `up` metric, which only exists for Prometheus scrapes. Agents push over OTLP, so `up` never exists. | `api/hosts.py` ~L125 | Every host shows "no data / silent" (UI: "0 reporting, 446 silent", "Linux 0/110 up") even while 15 hosts send metrics. |
| M3 | High | Fleet / Collectors query `otelcol_process_uptime`; the pinned collector sends `otelcol_process_uptime_seconds_total`. Also hosts in node groups are listed as "unknown host". | `fleet.py` ~L108 | Agent versions and config drift never shown; Collectors page shows 0 reporting. |
| M4 | High | Capacity, At-risk and the default disk rules read `disk_used_pct`, `mem_used_pct`, `cpu_used_pct`; nothing produces these (no recording rule, no job). | `api/capacity.py:54`, `correlate/risks.py`, `health/default_rules.py` | Capacity stays "No capacity forecasts yet" although a disk grew from 60% to 91% in 7 days. |
| M5 | High | Apps that are not set up yet (placeholder URLs, missing token secret: `pack_up_reason` = `secret_missing`) raise **critical** `api_down` / `url_down` alerts and incident approval cards. A placeholder shared SSO did the same. | built-in rules in `jobs/registry.py` (`min(pack_up) < 1`) | With the example inventory: 33 critical alerts, Slack cards and 7 incident approval cards within 4 minutes of starting. On a fresh STG install this floods on-call before endpoints are filled in. Skip alerts when the reason is not_configured / secret_missing / placeholder. |
| M6 | Medium | Alert clears ~10.5 min after the app recovers. A failed poll writes `pack_up{state="error"}=0` as a separate series; the healthy poll writes `pack_up` without `state`, so the 0 lingers 5 min (lookback) before the 5 min resolve window starts. | pack poll writer | Slow "resolved"; wrong MTTR. Write one series per app (same labels) for up and down. |
| M7 | Low | CPU per core shows a single "all" bar (no `cpu` label from the collector). | host page | Per-core view cannot work with the default collector config. |

## Still open (not validated live)

- Metric baselines and anomaly detection on several days of real data (only 7 days of synthetic history was used).
- Avi, NAS, LDAP/SSO, Kubernetes, Dynatrace, Jira/GitHub issues, AI: not configured in this run.
- Teams ChatOps: only Slack was exercised live; Teams is covered by unit tests.


## Fix round (6 Dec, 18:30-19:05 UTC)

The fixes were made on a fresh snapshot (18:20 UTC) and tested there. They were then written into SENTINEL-Personal after checking that none of the 31 files had changed on the device since the snapshot. All 34 files on the device match the tested copies byte for byte. No git was run.

Tests after the fixes: backend **693 passed** / 2 skipped (was 674; 19 new in `tests/jobs/test_e2e_fixes_1206.py`), vitest **137** (was 136), tsc clean, eslint 0 errors (same 4 old warnings), build OK.

Re-run on the real rig (PostgreSQL 16, ClickHouse 24.8, VictoriaMetrics, collector 0.160 gateway and agent, fake upstreams):

| # | Fix | Where | Verified on the rig |
|---|---|---|---|
| 1 | Revision id kept. Before migrating, `migrations/env.py` creates or widens `alembic_version.version_num` to VARCHAR(64) on PostgreSQL. `sentinel/models.py` now imports the `db_query_stats` and `saved_searches` models. | `migrations/env.py`, `models.py` | Fresh DB: `upgrade head` reaches 0025 with all 25 tables. An existing DB at 0024 with the old VARCHAR(32) also upgrades, and downgrade works. |
| 2 | Node-group ids (`bitbucket/cluster-emea`) are now part of the PROD/STG scope. | `envscope.py` | Logs facets on PROD: Bitbucket 685 lines (was hidden), SonarQube 175, Artifactory 167. STG: Bitbucket 182. |
| 3 | ClickHouse times are made timezone-aware (UTC) in `counts`, `volume`, `pattern_counts` and `search`. The job also guards. This also fixes log times without a `Z`, which browsers showed in local time. | `stores/logs.py`, `jobs/predict_jobs.py` | `log_anomalies` runs. After a spike: error spike 9.4σ and error ratio 23.3σ on `bitbucket/cluster-emea`, plus 5 new-pattern anomalies. |
| 4 | The agent filter lets the probe's own scope (`sentinel-probe`) through at any level. Probe records now carry `severityNumber`. | agent templates (Linux and Windows), `probe/sentinel_probe/otlp.py` | The real probe `scan_watched_files` → agent → gateway → ClickHouse (severity 9, component `bitbucket/cluster-emea`) → `host_changes` row "modified". |
| 5 | New **Golden signals** table on Data readiness. Each key signal shows "OK", "No data yet" or "Needs exporter" (no SENTINEL collector writes that metric), with how to fix it. | `signal_coverage.py`, `api/readiness.py`, `ReadinessView.tsx` | Example inventory: 33 need an exporter, 15 OK, 13 no data yet. |
| 6 | Internal service latency reads `url_response_ms`. | `packs/internal_service/poller.py` | Unit test |
| M1 | CPU busy is the utilization gauge, else idle seconds ÷ all CPU seconds. Both are right without a per-core label. | `health/host_pct.py`, `api/hosts.py`, `api/infra.py` | The real agent host shows 4.2% (was 0%). The backfilled hot host shows 96%. Infrastructure health shows CPU 26.5%. |
| M2 | A host is up when `up` = 1 or its host metrics arrived in the last 5 minutes. Node groups using `discovery: hosts` use the same check. | `api/hosts.py`, `jobs/estate_jobs.py` | Hosts: 15 reporting (was 0). Linux 15/110 up. |
| M3 | Fleet reads `otelcol_process_uptime_seconds_total` (old name kept as a fallback). Last seen comes from any host metric. Node-group hosts count as expected, whatever the group's discovery. | `fleet.py` | Collectors: 15 reporting (12 on 0.160.0, 3 on 0.150.0, so version drift shows), 0 unknown hosts. |
| M4 | The worker (`evaluate_status`) writes `cpu_used_pct`, `cpu_10m_pct`, `mem_used_pct` and `disk_used_pct` (per `mount`) from host metrics every minute. Until those have a day of history, Capacity reads host metrics directly. | `health/host_pct.py`, `jobs/registry.py`, `api/capacity.py` | Capacity: `bb-emea-07` /var/atlassian at 91.5%, +4.5%/day, full on 8 Dec. `bb-emea-05` CPU 96%. Component health rules now have data. |
| M5 | Apps whose URLs are still example values (`example.internal`, FILL, changeme) are not polled. They get no "API/URL down" rules, and their pack-discovered groups write no "0 of N online". A missing token secret writes `pack_up_reason="secret_missing"` instead of `pack_up = 0`. Example LDAP or SSO hosts are "not configured". New setting `SENTINEL_ALERT_ON_PLACEHOLDER_ENDPOINTS` (default false; tests set it true). | `setup_check.py`, `jobs/registry.py`, `jobs/estate_jobs.py`, `config.py` | Fresh DB with the same inventory: 0 alerts for the 13 apps not set up (was 33 critical in 4 min). Only real ones fire: Bitbucket down (forced), Jenkins executors/agents, SonarQube queue, Artifactory storage 92% and replication 7 h behind. |
| M6 | `pack_up` is one series per app, up or down: the `state` label is dropped and the reason stays in `pack_up_reason`. | `jobs/registry.py` | Bitbucket recovered at 18:49:39 and the alert cleared at 18:56:17 (6.6 min, was about 10.5). What is left is the first poll and alert tick plus the intended 5-minute quiet period. |
| Licence | Written-out dates such as "Jun 18, 2027" are parsed. Endpoint licences with no `date_format` accept them too. | `timeutil.parse_date_lenient`, Artifactory pack, `packs/endpoints.py` | Licences page: Artifactory 199 days, expires 24 Jun 2027. |

Found during the re-run and fixed in the same round:

| # | Problem | Fix | Verified |
|---|---|---|---|
| F1 | **The real cause of the false `artifactory_api_down`.** Artifactory's `usedSpace` is "46 TB (92.0%)", so `float()` failed and the poll wrote `pack_up = 0`. (The report blamed the licence date; that was a separate bug.) | `_used_pct` reads the number before `%`. | `pack_up` 1. Storage 92% now raises the real storage warning. |
| F2 | SonarQube licence failed on every poll (`expiresAt` "2027-03-06" is a bare date, so it was naive). | `parse_date_lenient` | Licences page: SonarQube 89 days. |
| F3 | Read-only and pseudo file systems (squashfs, ISO, tmpfs) count as 100% full, so the real host showed disk 100% and would page. | `FS_UTIL` skips `mode="ro"` and pseudo types. Used by hosts, capacity, derived `disk_used_pct` and the disk-creep predictor. | The real agent host shows disk 16.4% (was 100%). |
| F4 | Node groups with `discovery: hosts` whose host names are all example values wrote expected counts, so "0 of N online" alerts fired (Fortify, TeamCity, Performance Center, Jenkins). | Same not-configured rule as M5. | Those alerts are gone. |

UI sweep after the fixes: all 54 pages and 4 detail pages load with live data, with no crashes or console errors, each under 0.72 s. Only Traces returns 503, by design (tracing is off). API sweep: 152 GET calls on PROD and STG, no 5xx except Traces.

Still open: none (Steps 1–6 completed 2026-12-09: Step 1 -> #8, Step 2 -> #9–#10, Step 3 -> #11–#12, #15–#16, Step 4 -> #13, #18, Step 5 -> #14, #19, Step 6 -> M7 + docs).
