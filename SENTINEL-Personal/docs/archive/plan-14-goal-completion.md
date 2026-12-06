# Plan 14: finish SENTINEL for production

Written 2026-12-05 by Claude for Antigravity. This plan follows **Plan 13** (`docs/performance-and-demo-plan.md`, page speed and stg_demo sample data). Finish Plan 13 before you start here.

## Implementation status (2026-12-05, built by Claude)

All five parts are built in this folder. Tests: backend 592 pass (plus Antigravity's own `test_every_view_has_data` excel-dashboards case, still failing as before), frontend 109, probe 16, `tsc` and `eslint` clean, migration 0022 checked with `alembic upgrade/downgrade/check` on PostgreSQL 16. Things only a real install can prove are in `validation-test-plan.md` Part 6 (P1 to P7).

| Part | What was built | Where |
|---|---|---|
| A | `/api/readiness`, `sentinel readiness`, Data readiness page, sidebar dot, every tile explains why it is empty | `sentinel/readiness.py`, `api/readiness.py`, `views/readiness/` |
| B | Probe connections + ingest, k8s PV → NFS links, FailedMount events into correlation, Avi VIP addresses, Discovered panel, two new drift kinds | `probe/.../connections.py`, `inventory/connections.py`, `collect/pollers/k8s_volumes.py`, `views/inventory/DiscoveredPanel.tsx` |
| C | VIP vs localhost feed, real root on verdicts, weight tuning + calibrated confidence, At risk list (Correlation tab and Home tile), missed incidents (daily job + Management table) | `correlate/tuning.py`, `correlate/risks.py`, `correlate/missed.py`, migration `0022` |
| D | Per-app `tracing:` block (off by default), gateway traces pipeline (tail sampling, span metrics, service graph, ClickHouse `otel_traces`), host agent forwards traces, `agents render-tracing`, Java agent 2.27.0 pinned (SHA to fill), `/api/services`, `/api/traces`, Services and Traces views, app Transactions tab, `calls` links | `stores/traces.py`, `api/traces.py`, `collect/tracing_agent.py`, `views/traces/` |
| E | stg_demo data for all of the above, docs (inventory, go-live, validation, demo checklist), e2e route checks | `demo/correlation_seed.py`, `demo/traces.py`, `docs/` |

**Design gaps closed after Plan 14 (2026-12-05).** An audit against the design doc found three gaps; Praveen also asked for an issues view. All built: SSO sign-in (OpenID Connect, roles from AD groups, `sentinel/auth/sso.py`), on-call rota read from the wiki (`sentinel/oncall/sync.py`, job `sync_rota`), Versions & drift with OS donuts, group drift and end of support (`api/versions.py`, OS from the probe's SBOM upload), and the Open issues view with Jira and GitHub (`sentinel/issues/`, job `sync_issues`, migration `0023`, app Issues tab). Checks for a real install: `validation-test-plan.md` Part 7 (Q1 to Q5).

**Last unwired parts connected (2026-12-05).** Golden journeys now run from the app YAML (`journeys:`, job `run_journeys`, Health checks → Journeys with the failed step); `sentinel agents render-k8s` writes the Kubernetes Helm values; the optional Dynatrace feed lists open problems on Alerts & on-call (job `sync_dynatrace`); NAS shares can be read over SNMP v2c (`protocol: snmp`); Certificates & licences now lists real certificates (URL checks and Avi VIPs, each certificate once) instead of demo data only; the Avi poller reads the documented API shapes (name under `config`, paged lists, pool-inventory counts, analytics series, certificates) and `sentinel capture-avi` saves real answers to check. Checks for a real install: `validation-test-plan.md` Part 8 (R1 to R6).

Deviations from the plan text: readiness is fetched once by the layout instead of inside `/api/bootstrap` (keeps bootstrap fast); tuning is computed when the page asks, not by a weekly job; the Java agent sends to the host agent on 127.0.0.1:4318 instead of straight to the gateway, so no token goes into app settings.

## The goal, and what "done" means

The product goal: a god's view of the apps and the infrastructure they run on. Every infrastructure issue must be linked to the apps it hits now (problems) and the apps it will hit next (at risk, outage prediction).

Praveen's handover expectation: when the code is ready, he installs it in prod and fills in the real endpoints. When the network flows and other prerequisites are in place, SENTINEL shows data. **Done means:**

1. Every view and tile shows real data, or says exactly why it can't. For example: "Avi controller URL is still FILL in shared.yaml", "no samples from the gateway for 10 minutes", or "secret avi-readonly not found in CyberArk". A bare "No data" is not acceptable.
2. Dependencies the YAML does not declare are discovered and shown: server-to-server connections, Kubernetes volumes on NAS, and service calls from traces.
3. Correlation uses every signal the code already has a slot for: VIP vs localhost, Kubernetes mount events, and operator verdicts.
4. Phase 2 application tracing is in place (service map, transactions, traces), switched off by default.
5. Every new view has stg_demo sample data, so Praveen can check it on his laptop before prod.

## Rules (same as before)

- Fresh code only. Never copy from `sentinel-webdesign`, but you may read it for reference.
- No git commands. Work in the local folder.
- Every vendor field name not checked against a real system goes in YAML `endpoints:` or a setting with a default, and is marked "not checked" in `docs/validation-test-plan.md`.
- Every new collector, view and correlation rule gets a switch (`api/switches.py`), and is gated (`api/view_gate.py`).
- Every new table gets an Alembic migration (next number after the highest in `backend/migrations/versions/`) and a retention rule in `sentinel/retention.py`.
- Every new view gets stg_demo data (`sentinel/demo/`), an entry in `docs/demo-field-checklist.md` and a route in `frontend/e2e/demo.spec.ts`.
- Tests for every task. The full backend, vitest, tsc, eslint and Playwright suites must pass at the end of each part.
- Claude reviews after each part (A, B, C, D) before the next one starts.

## Order

| Part | What | Why this order |
|---|---|---|
| A | Data readiness: show data or the reason | Needed for the prod handover. Small. |
| B | Automatic dependency discovery | The core of the correlation goal |
| C | Correlation quality and outage prediction | Uses B's links |
| D | Phase 2: application tracing (APM) | Largest; needs an app restart change per app |
| E | Final validation and handover | |

---

## Part A. Data readiness: every tile shows data or the reason

Today `shared/EmptyState.tsx` only says "No data". `setup_check.py` finds FILL values and missing secrets at install time, and `doctor.py` checks TCP flows. Nothing connects these to the screen.

### A1. Data source registry (`backend/sentinel/readiness.py`, new)

A `Source` has an `id`, a `label`, the `views` that need it, and three checks:

- **configured:** settings and inventory have no FILL or placeholder values (reuse `setup_check.PLACEHOLDER`), and the source's switch is on.
- **secret:** the secret it needs can be fetched (reuse `setup_check.needed_secrets`; cache the result for 5 minutes, and never return the value).
- **data:** the newest sample of its key metric, from `max(timestamp(<metric>))` in VictoriaMetrics, or the job metrics (`sentinel_job_last_run_seconds` and the job state shown on Platform health) for API pollers. Fresh means newer than 3 × the collection interval.

The state is one of `off` (switched off), `not_configured`, `secret_missing`, `no_data`, `stale` or `ok`. Each state carries a one-line `reason` and a `fix` that names the file, the key or the flow (from `flows.all_flows`).

Sources (per app where it applies):

- host agents (`system_cpu_utilization` by `sentinel_app`)
- sentinel-probe (`sentinel_probe_up`)
- Avi (`avi_vs_up`) and Avi pool discovery (newest `discovered_links` row with source `avi`)
- NAS (`nas_used_pct`)
- URL checks (`url_up`)
- database receivers (`postgresql_backends`, `db_*`)
- Kubernetes (`k8s_node_condition_ready` or whatever the cluster values export; read `k8s-cluster-values.yaml.j2`)
- each app pack (its first key signal, from the pack's `signals()`)
- logs (newest row in ClickHouse for the app)
- ServiceNow (`sync_changes` job state)
- LDAP and SSO sign-in
- CyberArk
- SMTP (last send result)
- AI endpoint
- traces (Part D)

### A2. API and view

- `GET /api/readiness` returns every source, its state, reason, fix and last-data time. It also returns `views: {view_id: [source ids]}`. Cache it for 30 seconds. It follows the env toggle: PROD and STG use their own inventory, and stg_demo reports every source `ok` with a `demo` flag.
- New view **Data readiness**: view id `readiness`, in the Administer group after Collectors & agents, phase 1. Tiles:
  - summary counts by state
  - a table of sources grouped by app with the reason and fix, filterable by state
  - a "views affected" column
- The `/api/bootstrap` response (Plan 13) gets `readiness_summary: {view_id: worst_state}`. The sidebar then shows a small amber dot next to a view whose sources are not `ok`.

### A3. Tiles say why they are empty

- `EmptyState` gets an optional `sources?: string[]` prop. When it is given and the bootstrap shows any of those sources not `ok`, it shows the first non-ok source's reason and a link: "Why? → Data readiness".
- Go through every view and pass the sources each data tile needs. The `views` map from A2 is the single source of truth: add a test that every view id in `shell/nav.ts` (except demo, features and settings) has at least one source.
- An API that returns `degraded: true` (store down) must show "Metrics store not reachable" on its tiles, not "No data".

### A4. Install and go-live

- `sentinel readiness` CLI prints the A1 table, and `sentinel doctor` includes it.
- `docs/go-live-checklist.md` gets a final step: "Open Data readiness; every source you use is `ok`, the rest are switched off." Add the per-source fix list as an appendix, generated from the code by `sentinel readiness --markdown`.

**Tests:** each state, for one API poller and one metric source. The view test checks that the reason shows on an empty tile.

---

## Part B. Automatic dependency discovery

Today links come from YAML plus Avi pool members (`collect/pollers/avi.py`, `inventory/links.py`). Add three more discovered sources. All of them go through `record_links` and show on the map, the drift report and the Correlation view, with `source` and `last_seen`.

### B1. Server-to-server connections (probe)

- In the probe, add `checks/connections.py`:
  - On Linux, read ESTABLISHED rows from `/proc/net/tcp` and `/proc/net/tcp6` (local address, remote address and port). `checks/tcp.py` already parses these files; share the parser.
  - On Windows, run `Get-NetTCPConnection -State Established` through `powershell -NoProfile -Command ... | ConvertTo-Json` with a 10-second timeout. `checks/tcp.py` returns nothing on Windows today, so fix that too.
  - Aggregate by (remote IP, remote port, local listening port or "client"). Drop loopback, ports in `ignore_ports` (probe config, default 22, 3389, 5985, 5986, 4317, 4318), and the gateway's own address.
  - Send at most 500 rows per host every `connections_interval_s` (default 300).
- In the backend, `POST /api/ingest/connections`, using the same token check as `/api/ingest/sbom`. Each pair `host:<this host>` → `host:<remote>` becomes `Link(kind="connects_to", source="probe")`, with the port in `detail`.
  - A remote IP that matches `inventory.host_ip` becomes its host node.
  - An IP that matches an Avi VS address (B4) becomes the `avi:` node.
  - Any other IP stays `ip:<address>`, `declared=False`.
- In `inventory/depmap.py`:
  - Add `connects_to` to the link kinds.
  - `needs()` follows `connects_to` from client to server.
  - `apps_using` counts a host reached by `connects_to` as used by the client's apps.
- In `inventory/drift.py`, add two findings:
  - `undeclared_dependency` (info): hosts of app A talk to hosts of app B, but A has no `depends_on_apps: [B]`.
  - `unknown_peer` (info): a host talks to an IP that is in no hosts file and not an Avi VS, shown when 2 or more hosts of an app talk to it.
- Add a collector switch `connections` (default on), and the probe config key `connections: true`.

### B2. Kubernetes volumes on NAS

- New poller `collect/pollers/k8s_volumes.py`. It uses the k8s_cluster component's API URL and read-only token (secret from YAML). It lists PersistentVolumes, keeps `spec.nfs.server` and `spec.nfs.path` (and CSI NFS `volumeAttributes` server and share), and lists the PVCs and the pods that use them.
  - Links: `k8s:<cluster>/<namespace>` → `nas:<path>`, kind `mounts`, source `k8s`.
  - Add the node kind `k8s` to the dependency map, with its label being the cluster and namespace.
  - A namespace maps to an app through a new optional YAML field on the k8s component: `namespaces: [ci-jenkins, ...]`.
- Add a job `discover_k8s_volumes` every 15 minutes, with the collector switch `k8s_volumes`.
- The token needs `get` and `list` on persistentvolumes, persistentvolumeclaims and pods. Write this in `deploy/README.md` and `docs/validation-test-plan.md`.

### B3. Kubernetes mount events into correlation

`correlate()` already takes `k8s_events` and has the `k8s_volume_mount` rule, but `jobs/correlate_jobs.py` never passes them.

- Read the last `group_window_minutes` of Kubernetes events with reason FailedMount or ProvisioningFailed. The `k8sobjects` receiver already ships them to the logs store. Use the ClickHouse log reader with a fixed query, and look up the store's event fields in `collect/templates/k8s-cluster-values.yaml.j2`.
- Map each event's volume to a NAS path with the B2 links, and from there to the shared NAS item: `nas_shared`.
- Pass the result as `k8s_events`.

### B4. Avi VS addresses

`collect/pollers/avi.py` reads virtual services. Store each VS's VIP address (`vip[].ip_address.addr`, not checked; put it in `endpoints:`) as a `discovered_links` row `avi:<vs>` → `ip:<vip>`, kind `has_address`, source `avi`. B1 uses it so that connections to a VIP map to the VS.

### B5. Map view

The Inventory and Impact map views draw discovered links dashed, with a filter by source (yaml, avi, probe, k8s, traces) and a "discovered only" toggle. Discovered nodes not in YAML get a dotted border and a "not in inventory" tag.

**Demo data:**
- 30 connection links across the demo apps, including one undeclared app-to-app dependency and one unknown peer.
- One Kubernetes namespace on `/vol/demo_artifactory`.
- One FailedMount event that turns `demo-prb-nas` into a k8s-mount case on the next reseed. Keep the existing case and add `demo-prb-k8s`.

**Tests:**
- connection parsing for Linux and Windows JSON fixtures
- the ingest endpoint (token, size limit, IP mapping)
- depmap `connects_to` in `needs` and `apps_using`
- the two drift kinds
- k8s PV parsing (NFS and CSI)
- the correlate job passes `k8s_events`, so a FailedMount gives a shared NAS problem

---

## Part C. Correlation quality and outage prediction

### C1. VIP vs localhost feed

`correlate()` takes `vip_local_stats`, but the job never passes it. Add `_vip_local_stats(ctx, inv)` in `jobs/correlate_jobs.py`. For each `avi_vs` component:

- `vip_p95_ms` = `quantile_over_time(0.95, avi_vs_response_ms{vs=...}[15m])`
- `vip_baseline_ms` = the 7-day median of the same series (or the BaselineRow when it exists)
- `local_p95_ms` and `local_baseline_ms`: the same over `sentinel_probe_localhost_ms` for the hosts that the VS routes to (`routes_to` links), else the hosts of the components it fronts

Use one VictoriaMetrics query per metric (by `vs` and `host`), not one per VS. Add a test with a fake metrics client.

### C2. Verdicts teach the engine

- `POST /api/problems/{id}/verdict` gets an optional `actual_root` (a map node id) when the verdict is `wrong_root`. The Correlation view gets a "Mark the real root" picker built from the chain nodes. Add a migration for the new column.
- Weekly job `correlation_review` stores, per reason type (fan_out, started_first, servicenow_change, host_file_change, vip_vs_local, shared_suspect, the shared rules), how often the top candidate with that reason was confirmed or wrong. Keep the last 90 days.
- The Settings page gets a "Correlation tuning" panel:
  - the hit rate per reason
  - a suggested weight for each (current weight × confirmed share ÷ the average confirmed share, rounded, between 1 and 20)
  - the current `correlation.yaml` values

  Nothing changes on its own: the admin edits `correlation.yaml`. Show a copy-ready YAML snippet.
- `confidence_for()` uses the measured confirmed share for the root's top reason when at least 20 verdicts exist. Otherwise it keeps the current formula.

### C3. Outage prediction ("what will break next")

A new Home tile and an **At risk** tab on the Correlation view, built from the dependency map. Each item lists the apps that use the item, through `apps_using`, and their owners.

- **Runway:** disk, NAS and PVC runway under 3 days (from `forecast.py`). The tile lists the apps behind that disk or share.
- **Expiry:** certificates and licences expiring within 14 days, with the apps fronted by that VIP or using that product.
- **Upcoming changes:** ServiceNow changes in the next 72 hours on a shared item, a host, a VIP or a NAS. Each shows its blast radius before the change starts. This is the "going to impact" view from the design.
- **Single points of failure:** a node used by 3 or more apps with only one member behind it (a VS with one pool member, a group with one host).

Add `GET /api/risks`, cached for 5 minutes, and its own switch.

### C4. Missed detections

A daily job compares ServiceNow incidents (read-only, last 7 days, on the CIs of the inventory) with SENTINEL problems within ±30 minutes. Management summary gets a "Missed by SENTINEL" table with the incident, the CI and what data existed then (readiness state at that time if stored, else now). This is backlog idea 3.

**Demo data:**
- 25 verdicts spread over the reasons
- one wrong root with `actual_root`
- 4 risk items, one of each type
- 2 missed incidents

**Tests:**
- the VIP feed builds stats only when both series exist
- weight suggestion arithmetic
- the risks API for each type
- missed-detection matching, inside and outside the window

---

## Part D. Phase 2: application tracing (APM)

Most of the apps are Java (Jenkins, Bitbucket, Artifactory, TeamCity, SonarQube, Nexus IQ, Fortify SSC). The OpenTelemetry Java agent needs no code change, but each app needs a restart through a ServiceNow change. Tracing is off by default (collector switch `traces`), so prod can go live without it.

### D1. Gateway and storage

- In `collect/templates/gateway.yaml.j2`, add a `traces` pipeline: otlp → memory_limiter → `tail_sampling` → batch → clickhouse exporter (traces table `otel_traces`, TTL from `SENTINEL_TRACE_RETENTION_DAYS`, default 7).
  - `tail_sampling` keeps errors, keeps spans slower than `trace_slow_ms` (default 2000), and keeps `trace_sample_pct` (default 10) of the rest.
  - Only render the pipeline when the switch is on. Run `otelcol validate` in the tests, as the other gateway tests do.
- Add the `spanmetrics` connector: traces → metrics (`calls_total` and the `duration` histogram by service, span name and status) → the VictoriaMetrics exporter. Alerts, SLOs and Home can then use them without querying ClickHouse.
- In `pre-req/03-clickhouse-rhel/`, add the `otel_traces` table and the replicated and distributed definitions, following the logs tables. Add a size estimate to `deploy/README.md`.

### D2. Agent rollout

- Add an app YAML block:

  ```yaml
  tracing:
    enabled: false
    service_name: jenkins
    components: [controller-1, ...]
    sample_pct: 10
  ```

- `sentinel agents render-tracing --app jenkins` writes, per component, the JVM options:
  - `-javaagent:<path>/opentelemetry-javaagent.jar`
  - `OTEL_SERVICE_NAME`
  - `OTEL_RESOURCE_ATTRIBUTES` with `sentinel_app`, `sentinel_component` and `host`
  - `OTEL_EXPORTER_OTLP_ENDPOINT` = the gateway

  It also writes where each product reads them: Jenkins `JAVA_OPTS` in the service config, Bitbucket `_start-webapp.sh` / `setenv.sh`, Artifactory `system.yaml` `shared.extraJavaOpts`, TeamCity `TEAMCITY_SERVER_OPTS`, SonarQube `sonar.web.javaAdditionalOpts`, Nexus IQ `config.yml` / service wrapper. Mark every path "not checked" in the validation plan.
- Pin the agent jar version in `deploy/versions.json` with its SHA-256, and ship it in the offline bundle (`deploy/build-bundle.ps1`).
- Update the Collectors & agents view: per component, show tracing on or off and the last span seen.

### D3. Back end

New `stores/traces.py`, a ClickHouse reader with fixed, parameterised queries and the same failover as the logs reader:

- the service map: edges from parent/child spans across `service.name`, plus calls to external hosts from `net.peer.name` / `server.address`, over the last 15 minutes or the time picker range
- RED per service and per operation: rate, error % and p50/p95/p99, from spanmetrics in VictoriaMetrics, not ClickHouse
- slow and failed traces: a list with filters (service, operation, min duration, status, time range)
- one trace: all its spans for the waterfall

APIs, all behind the `traces` view switch: `/api/services`, `/api/services/{name}`, `/api/traces`, `/api/traces/{trace_id}`.

Feed the dependency map: each service-map edge between two known apps becomes a `calls` link (source `traces`), so correlation and the blast radius use real call paths. Each edge to a database or host becomes `calls` to that node.

### D4. Views (Observe group, phase 2)

- **Services:**
  - the service map, using the same SVG approach as the Correlation chain, with nodes coloured by error rate
  - a RED table
  - a click on a service opens its operations and recent slow traces
- **Traces:** a filter bar, a result list, and a waterfall detail with span attributes. A "Logs for this trace" link opens Logs filtered by `trace_id`, when the app logs it.
- **Application page:** a new Transactions tab with the RED tiles and top slow operations for that app.
- **Correlation view:** when the root or an affected component has tracing, show "Slowest operations in the problem window" in the Why tile.

### D5. Logs ↔ traces

The logs pipeline already stores attributes. Map `trace_id` and `span_id` when the log line or OTLP record has them, and show a link from a log line to its trace.

**Demo data:**
- `DemoTraceStore` (in-process, like `DemoLogStore`) for 6 demo services, with realistic call paths: Jenkins → Artifactory, Jenkins → Bitbucket, SonarQube → its DB
- spanmetrics series from `demo_feed`
- 2 slow traces and 1 failed trace that line up with `demo-prb-nas`

**Tests:**
- the gateway config with traces validates
- the agent option rendering per product
- the trace store queries (with a ClickHouse test container if CI has one, otherwise a fake)
- service-map edge building
- `calls` links in the dependency map
- the views render demo data

---

## Part E. Final validation and handover

1. Run every suite. Also run Playwright `frontend/e2e/demo.spec.ts` over every view in stg_demo, and the Plan 13 speed checks: first tile under 1 second on the laptop with stg_demo.
2. Extend `docs/validation-test-plan.md` with the new items for the real environment:
   - B1 on Windows and RHEL hosts
   - B2 PV fields on the real cluster
   - B4 Avi VIP field
   - D2 agent options per product on a staging instance
   - D1 ClickHouse traces volume after 24 hours
3. Update `docs/go-live-checklist.md`, the order Praveen follows in prod:
   1. VMs and flows (`sentinel doctor`)
   2. install
   3. fill `sentinel.env`
   4. CyberArk secrets
   5. inventory FILL values
   6. agent and probe rollout in waves
   7. Data readiness all `ok` for what is used, the rest switched off
   8. switch views on
   9. later, tracing per app through changes
4. Update `README.md` and `docs/inventory.md` (Claude regenerates `Details.md` at review) for the new YAML fields: `namespaces`, `tracing`, probe `connections` and `ignore_ports`.
5. Hand back a report `docs/plan-14-report.md`: what was built, the test counts, and the "not checked" list.

## What Praveen must provide for prod (prerequisites)

Without these, Data readiness shows the source as not `ok`, with the reason:

- the network flows from `sentinel ports` / `deploy/PORTS.md`, including probe → gateway 4318 and the gateway → ClickHouse
- CyberArk safes with every secret `sentinel setup-check` lists
- read-only accounts:
  - Avi
  - NAS (REST or SNMP)
  - each app's API token
  - PostgreSQL monitoring users
  - a Kubernetes token with list on PV, PVC, pods and events
  - the ServiceNow integration user
  - an LDAP bind account
- the agent and probe rollout on all servers (Ansible playbooks and Windows scripts in `pre-req/02-agent-and-probe/`)
- for tracing only: one ServiceNow change per app to add the Java agent and restart it
