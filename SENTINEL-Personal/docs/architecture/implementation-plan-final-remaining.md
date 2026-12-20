# SENTINEL: remaining work after the 20 Dec ship rounds (plan for Antigravity)

Written 20 Dec 2026 by Claude, after Praveen asked to stop building and hand the rest to Antigravity.

This file lists **only what is still open** from
[implementation-plan-final.md](implementation-plan-final.md). Everything else in the final plan was
built and tested by Claude in ship rounds 1 to 13 (see
[../validation/ship-round-1220.md](../validation/ship-round-1220.md) and
[../changes-2026-12-20.md](../changes-2026-12-20.md)). Where this file and the final plan differ,
**this file wins**: it reflects the code as it is on disk today and the decisions Praveen made on 20 Dec.

## 0. Rules (unchanged, read first)

1. Work in `SENTINEL-Personal` only. **Do not run any git command.**
2. "Built means wired": a function nobody calls is not done. Every new metric has a producer, a reader
   (tile, rule or key signal) and a test.
3. **No fake values.** Unknown endpoints, names and prices are `FILL-...` placeholders. A placeholder
   component shows "disabled / Not filled in yet" and is never polled.
4. No new pip or npm dependency (no `cryptography`). Collection is read-only; secret values are never
   logged; PVWA never retrieves passwords; the agent-file parser never reads `-secret`.
5. Health decision (Praveen, 20 Dec): `stale`, `unreachable` and `unknown` **count as down** in SLOs
   and reports. Login (Praveen, 20 Dec): SSO, LDAP or username/password for **every** role;
   `SENTINEL_ADMIN_REQUIRES_SSO` stays `false`.
6. Next free Alembic number: **0031** if round 14 (section 1) is not applied, **0032** if it is.
7. After each step: full backend suite (`pytest -q tests` with `OTELCOL_BIN` set), probe tests,
   `npx vitest run`, `npx tsc --noEmit -p .`, `npx eslint` on changed files. Zero failures, and the
   skip count must not grow (today: 2 skipped). Write results in
   `docs/validation/remaining-plan-progress.md` (create it; one section per step).
8. Docs move with the code in the same step (README, RUNBOOK, inventory guide, `sentinel.env.example`).

Baseline on disk today (after round 13): backend 994 passed / 2 skipped, frontend vitest 240,
Playwright e2e 12/12, Alembic head `0030_alerts_open_component`.

## 1. Step R14: round 14 (built and tested by Claude, NOT yet on disk)

Claude built these in a test copy and stopped before writing them to `SENTINEL-Personal` (Praveen
asked to stop). **Antigravity builds them from this description, first**, because two are go-live bug
fixes. Claude's tested copy is kept outside the folder and can be compared during validation.

Tested in the copy: full frontend suite 244 passed, tsc and eslint clean, migration 0031 up/down/up on
PostgreSQL 16 and SQLite, targeted backend suites green (full backend run recorded in the progress
file when written).

| Item | What | Files |
| --- | --- | --- |
| **Bug** nightly log archive | The real ClickHouse store had no `query_arrow`, so `archive_logs` crashed every night. Now: count first, skip if the file already has the same row count, stream Arrow blocks into a `.part` Parquet file, then rename; node failover; timeout 3600 s. Tested on 1,987,200 real rows (2.8 s, 229 MB). | `jobs/archive_logs.py`, `stores/logs.py` (`query_rows`, `query_arrow_stream`), `jobs/registry.py` |
| **Bug** detected alerts never synced | Anomaly and SLO-burn alerts read `ctx.state["alert_engine"]`, which production never sets. Now `ctx.alert_engine` first. | `jobs/predict_jobs.py` |
| E1.3 Drain3 state | Miners saved to `log_template_state` after each run and on worker stop (SIGTERM), only by the lock holder; loaded at start and when another node saved newer state. Max 2000 templates per miner. | `predict/log_patterns.py`, `jobs/predict_jobs.py`, `worker.py` |
| E4.2 before/after (part) | `audit.record(before=, after=)`; used by maintenance create, alert rule create, anomaly tuning reset and verdicts, problem verdict, alert noise. Audit view shows a change list. | `audit.py`, `api/maintenance.py`, `api/alerts.py`, `api/anomalies.py`, `api/problems.py`, `frontend/src/views/access-audit/auditDiff.ts`, `AccessAuditView.tsx` |
| E4.3 audit export | Job `audit_export` 00:45 UTC writes `<archive_dir>/audit/daily/audit-YYYY-MM-DD.jsonl.gz` with the hash fields; idempotent. | `audit.py`, `jobs/registry.py` |
| E3 per-item ladder | `expiry_ladder_days` on a credential: series labelled `ladder="custom"` (default rules skip them) and the job raises its own alerts `credential-expiry/<cred>/<step>d`. Daily digest gets "Certificates and credentials expiring soon". | `jobs/credential_jobs.py`, `jobs/registry.py`, `subscriptions.py` |
| E5.2 alert precision | Migration `0031_alert_noise` (`alerts.noise`); "Ack as noise" / "Mark as noise" in Alerts; Leadership shows alert precision % and duplicate alert %. | `migrations/versions/0031_alert_noise.py`, `alerts/engine.py`, `api/inbox.py`, `api/leadership.py`, `AlertsView.tsx`, `LeadershipSummary.tsx`, `leadership/types.ts` |

New tests in round 14: `tests/predict/test_drain3_state_e1.py`, `tests/test_audit_before_after_e4.py`,
`tests/jobs/test_archive_logs.py` (rewritten), `tests/jobs/test_detected_alerts_wiring.py`,
`tests/test_expiry_ladder_e3.py`, `tests/api/test_alert_noise_e5.py`,
`frontend/src/views/access-audit/auditDiff.test.ts`.

In Claude's copy the full backend run gave 1020 passed / 2 failed / 2 skipped. Fix these when building R14:
`tests/test_access_e2_e4.py::test_expiry_ladder_rules_one_per_step` (the rule queries now carry
`{ladder!="custom"}`; update the test's expected query) and
`tests/demo/test_demo_gaps_1220.py::test_worker_anomaly_jobs_never_close_or_alert_demo_rows` (check it
still passes once detected alerts read `ctx.alert_engine`; demo rows must never alert).

Known limits of round 14 (write them in the RUNBOOK if built): a custom-ladder alert resolves on a day
the credential scan fails; a worker restart can re-send alerts that were already firing (existing
behaviour).

## 2. Step H: health and coverage leftovers (2 days)

### H1 C2 leftovers
1. Per-component `freshness_seconds:` in app YAML (inventory model + `_TEMPLATE.yaml`); the evaluator
   uses it instead of the global 24 h window for `stale`.
2. Health objects in `/api/apps/{app}` and Health checks get `last_success_at` and `collector_error`
   (last poll error text, secrets redacted).
3. STG_DEMO: one stale app, one unreachable controller.
4. Tests: custom freshness, fields present, demo rows render `Stale` / `Unreachable` pills.

### H2 Avi pool member state (real poller)
`avi_pool_member_up{pool, member}` is written only by the demo today. The real Avi poller
(`collect/pollers/avi*`) writes counts and `avi_pool_member_enabled`. Add the per-member up series
from the same pool runtime call (no extra call); test with a captured runtime reply in `fixtures/`.

### H3 Fortify
Sensors online % (`fortify_sensors_online_pct`) and licence days left, with rules in
`packs/fortify/rules.yaml`. Endpoint must be checked on the installed version (placeholder path in
pack config until then; never guessed).

### H4 B5 Xray topology (blocked)
Needs **one sample reply** from Praveen's Xray (`/xray/api/v1/system/...` router topology). Do not
build until the sample is in `packs/artifactory/fixtures/`. Until then each Xray URL is one member
(current behaviour, documented).

## 3. Step D1: network paths, rest (2 days)

Done already: derived paths into `probe.json`, `connectivity.yaml` add/disable/`expect: blocked`,
`probe_path_up` with `expect` label, rules path-down / should-be-blocked.

Open:
1. `probe/sentinel_probe/checks/paths.py`: add TLS handshake ms, cert days left, SAN match, HTTP
   status and ms (stdlib only). Metrics `probe_path_tls_ms`, `probe_path_http_ms`,
   `probe_path_cert_days_left`. A blocked path stays TCP connect only.
2. Central fallback: worker job `central_paths` runs the same checks from the SENTINEL VM for `from`
   groups with no probe host; label `from_host=sentinel-<site>`; UI says "checked from SENTINEL, not
   from source".
3. Linux probe `probe_tcp_retrans_pct` from `/proc/net/snmp`; NIC bandwidth % when `nic_speed_mbps`
   is set in the hosts ini; rules on `system.network.errors` / `dropped`.
4. Rule: connect time 3x baseline for 10 min (warn).
5. CLI `sentinel paths --export <file.csv>`: from host group, to host:port, expect (firewall request
   list for the network team). Document in `docs/rollout/cli-debug-guide.md`.
6. Dependency map edges coloured by `probe_path_up`; `correlate/rootcause.py` treats a failing path
   as a candidate cause for the `from` side.
7. Tests: local TCP/TLS (self-signed)/HTTP test servers, blocked path, fallback label, CSV, map edge,
   root-cause candidate.

## 4. Step D2: Kubernetes control plane (2.5 days)

Today: `k8s_cluster` receiver (Ready/Memory/DiskPressure), `k8sobjects` watching `events` only,
`api/kubernetes.py` with cluster/namespace/workload pages.

Open:
1. `collect/templates/k8s-cluster-values.yaml.j2`: add `rolebindings` and `clusterrolebindings` to
   `k8sobjects` (into ClickHouse as change events); optional `prometheus` scrape of API server
   `/metrics` and CoreDNS `:9153` (targets are placeholders).
2. Daily job: privileged / hostNetwork pods via `connectors/k8s.py`; listed on the Kubernetes view
   (not an alert).
3. Each cluster API URL becomes a URL check (TLS days left).
4. Kubernetes view tiles: workloads below desired, HPA at max, node pressure, API p95, CoreDNS errors,
   RBAC changes (7 days), privileged pods. Every tile shows a reason when its data is missing.
5. Rules: unavailable replicas > 0 for 10 min (warn), HPA at max 30 min (warn), node not Ready
   (crit), Disk/MemoryPressure (warn), API p99 > 1 s 10 min (warn).
6. Tests: rendered config validates with `otelcol-contrib validate` (0.160), PromQL per tile, RBAC
   event parsed, privileged list.

## 5. Step D3: host depth, rest (1.5 days)

Today: `probe_service_up` (services) registered. `checks/cert_store.py` exists but is **not called**
from `probe/sentinel_probe/__main__.py`.

1. Register `cert_store` (Windows store + Linux `cert_paths:`); feed the Certificates page.
2. Patch age `probe_os_last_patch_days` (Windows newest hotfix, Linux newest package install); OS
   build as an info metric.
3. `probe_boot_time`; worker raises a "host rebooted" event when it changes outside maintenance.
4. Disk latency: Windows `LogicalDisk\Avg. Disk sec/Transfer` and `Current Disk Queue Length` in
   `agent-windows.yaml.j2`; Linux `disk.operation_time` / `disk.pending_operations` as key signals.
5. Server page sections: Services, Patch age, Certificates, Reboots.
6. Tests with captured command output for Windows and Linux; reboot event only outside maintenance.

## 6. Step D4: pack completeness and product signals (3 days)

Status on disk: rules missing for `github`, `generic`, `performancecenter`; `fixtures/` missing for
`aquasec`, `argocd`, `argoworkflows`, `internal_service`, `performancecenter`.

1. Add the missing `rules.yaml` (availability + freshness + own signals) and `fixtures/` + contract
   test per pack.
2. Parametrised test over `packs/*`: rules, fixtures and a contract test exist; every rule query has
   a producer (use `signal_coverage`).
3. Product signals from the final plan D4.1 table (TeamCity queue wait p95/agents by pool/VCS errors,
   Performance Center load generators and runs, JVM metrics for the Java apps, Nexus IQ oldest pending
   evaluation, Bitbucket webhook failures, Artifactory replication errors / remote cache hit, Aqua feed
   age). **Each endpoint must be checked on the installed version**; if it cannot be checked, add it as
   a placeholder in the pack config and list it under "to confirm" in the progress file.

## 7. Step D5: AI helper services (1.5 days)

Nothing built yet except the setting `ai_price_per_1k_tokens`.
1. Cluster gateway `prometheus` receiver with pod discovery for pods annotated
   `prometheus.io/scrape: "true"` in the app YAML `k8s_namespaces:` (placeholder).
2. `packs/internal_service` `profile: ai_service`: requests, latency p95, tokens in/out, 429, timeouts,
   failed tool calls, denied tool calls, queue depth (metric names per service in app YAML,
   placeholders).
3. Log patterns (prompt injection, tool call denied, policy violation, sensitive data blocked); pattern
   text placeholder in app YAML.
4. `GET /api/apps/{app}/ai-usage` with a readiness reason per value; cost = tokens x price, "price not
   set" when empty. `AiUsagePanel` reads it.
5. SENTINEL's own AI use in `ai/client.py`: `sentinel_ai_requests_total`, `sentinel_ai_tokens_total`,
   `sentinel_ai_latency_ms`, `sentinel_ai_redactions_total`.
6. Rules: 429 rate > 5 % 10 min (warn), denied tool calls > 0 (info, digest).
7. Tests: fixture `/metrics`, patterns, cost maths, readiness reasons, panel renders API data.

## 8. Step E: intelligence and own quality, rest (3 days)

1. **E1.1** `predict/baseline.py` keyed by `(metric, sentinel_app, env, region, instance)`; metadata
   (window, samples, fitted at, method) in `baseline_models` (table exists in
   `predict/model_state.py`); shown in Anomalies.
2. **E1.2** `correlate/rootcause.py` returns `evidence`, `counter_evidence`, `data_gaps` (dependencies
   stale/unknown) and `confidence`; `DiagnosisEvidencePanel` shows it; `api/explain.py` sends only this
   bounded, redacted evidence to the AI.
3. **E1.4** template novelty: a template is "new" for 24 h; rule "new error template in PROD" (warn).
   Needs E1.3 (round 14).
4. **E2.2** start-up check: fail if a fix action's secret equals any pack's read-only secret (compare
   secret *references*, never values in logs).
5. **E3** rest: `correlate/risks.py` uses `at_risk_days` (setting exists, not read); renewals set
   `verified` automatically when the served NotAfter moves past the old date on every backend; Avi
   member certificates (`avi_member_cert_days_left{vs, member}`, connect to each member IP with the
   VIP SNI; alert "partial rollout" when members differ); licence seats forecast ("seats full in ~N
   days", alert under 30 days) from `seats_used` / `seats_total`.
6. **E4.2** rest: `before`/`after` for settings, switches, inventory overrides, renewals, role
   changes, alert rule update/delete, maintenance update/delete, action policies (`api/settings.py`,
   `switches.py`, `api/inventory.py`, `api/renewals.py`, `api/auth.py`, `api/alerts.py`,
   `api/maintenance.py`). Parametrised test over each write path.
7. **E5.2** rest: MTTD (today `mttd_minutes: None`), time to probable cause, "Missed by SENTINEL"
   (incidents in ServiceNow with no SENTINEL alert first), monthly trend on Leadership/Management.
   A value that cannot be measured shows a reason, never a number.
8. **E5.3** resilience tests (pytest, no infra): pack 429 and timeout, bad certificate, DNS failure,
   ClickHouse down, VictoriaMetrics slow, worker restart mid-job. Each case must end as
   `unreachable` / `stale` / `unknown` (counted as down), **never `healthy`**.

## 9. Step G: docs, demo, final validation (3 days)

1. **G2** docs refresh. **Partly done by Claude on 20 Dec (19:30 UTC):** Details.md regenerated, and 20 Dec sections added to architecture.md, views-and-files-map.md, both .mmd files, inventory guide, production-readiness-map, PORTS.md, root README, AGENT_CONTEXT.md, docs/README.md. Still to do in G2: update those docs again for anything you build after that, then regenerate Details.md once more. Original G2 list: exactly as listed in the final plan G2 (architecture.md, .mmd flows,
   views-and-files-map, inventory guide + `_TEMPLATE.yaml`, rollout docs, PORTS.md, pre-req READMEs,
   env examples, AGENT_CONTEXT.md, root README). Regenerate `docs/architecture/Details.md` with the
   `make_details.py` script (Claude keeps it; ask Claude to run it at the end).
2. **G3** STG_DEMO for everything new (list in final plan G3), plus round 14 items (a noise-acked
   alert, a custom-ladder credential).
3. **G4** final validation: full suites with 0 new skips; `sentinel setup-check` and `sentinel doctor`
   on a placeholder config (every placeholder listed, nothing crashes); Playwright walks all menu
   entries and app tabs in STG_DEMO with no console errors and no empty panel without a reason.
   Hand over to Claude with the progress file and the changed-files list.

## 10. Order and size

| Step | Size | Depends on |
| --- | --- | --- |
| R14 round 14 | 3 days | none |
| H health/coverage leftovers | 2 days | none (H4 needs the Xray sample) |
| D1 paths rest | 2 days | none |
| D2 Kubernetes | 2.5 days | cluster access for testing |
| D3 host depth rest | 1.5 days | none |
| D4 packs | 3 days | installed versions for endpoint checks |
| D5 AI services | 1.5 days | D2 (cluster gateway) |
| E rest | 3 days | R14 |
| G docs, demo, validation | 3 days | all |

About 21.5 working days.

## 11. Still needed from Praveen / the teams (not code)

- One Xray router topology reply (H4).
- `SENTINEL_CYBERARK_PVWA_URL` and the PVWA expiry property name (`SENTINEL_CYBERARK_EXPIRY_PROPERTY`).
- Per-app `credentials:`, licence dates, Jenkins OC URLs, Nexus IQ node URLs (`avi_member`, `admin_port`).
- AI helper service metric names, namespaces and price per 1k tokens (D5).
- Installed versions of TeamCity, Performance Center, Nexus IQ, Bitbucket, Artifactory, Aqua for
  endpoint checks (D4).
