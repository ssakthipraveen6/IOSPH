# Plan 15: deep analysis, anomaly detection and the god's view (implementation plan)

Written 2026-12-05 for Antigravity, approved in scope by Praveen ("ok prepare implementation plan as 15").
Follows Plan 14 (`docs/plan-14-goal-completion.md`). Every task names the files, the code shape, the tests and the "done when" check.

**Goal (Praveen's words):** add the Dynatrace / New Relic and OpenSearch features that make sense, plus Claude's suggestions.
SENTINEL must detect anomalies in **logs**, **slowness** and **resource-usage increases**.
SENTINEL-Personal must be the **god's view**: one place for monitoring, the correlation engine, and infra and app management.

---

## 0. Rules (same as earlier plans)

- Work in the local folder only. No git commands.
- Log data stays inside the network. AI only through the internal API (`sentinel/ai`). Secrets only through `get_secret` (CyberArk).
- Every new collector, job, signal family and view has a switch and is listed on the Data readiness page (`sentinel/readiness.py` `SOURCES`).
- No made-up data. When there is no data, the tile says why (Plan 14 A).
- No new Python or npm dependency unless this plan names it. Plan 15 needs none: numpy, drain3, psycopg and clickhouse-connect are already in `backend/pyproject.toml`.
- Every new feature gets `stg_demo` data (Part F) and tests. Run the full backend, vitest, e2e and `alembic check` (PG16) at the end of each step.
- Keep the code clean: pure functions for maths and parsing, thin jobs and APIs.

### Checklist for a new view (used several times below)

1. `frontend/src/views/<id>/<Name>View.tsx` and a test next to it.
2. Route in `frontend/src/App.tsx`, menu entry in `frontend/src/shell/nav.ts`, icon in `NavIcons.tsx`, prefetch in `shell/prefetch.ts`.
3. View id in `backend/sentinel/api/switches.py` `ALL_VIEW_IDS`, API prefix in `api/view_gate.py` `API_VIEWS`.
4. Data sources in `readiness.py` `SOURCES` (`views=` includes the new id).
5. `tests/api/test_every_view_has_data.py` covers it with demo data.

---

## 1. Verdicts (what we build and what we skip)

**Have** = already built. **Add** = build here. **Adapt** = lighter version that suits admins and vendor apps. **Skip** = not worth it, reason given.

### 1.1 Dynatrace / New Relic

| # | Feature | Verdict | Task |
|---|---|---|---|
| D1 | Host metrics (CPU, memory, disk, network) | Have | |
| D2 | Process and technology detection | Add | B1 |
| D3 | Per-process CPU, memory, threads, open files | Add | B1 |
| D4 | JVM metrics (heap, GC, threads) | Add | B2 |
| D5 | Database top queries | Add | B3 |
| D6 | Code profiling | Adapt: on-demand capture through an approved fix action | B4 |
| D7 | Auto-instrumentation | Adapt: stays opt-in per app; helper for internal apps only | B5 |
| D8 | Tracing and service map | Have (Plan 14 D) | |
| D9 | Log-to-trace links | Add | C9 |
| D10 | Synthetic browser checks | Have (golden journeys) | |
| D11 | Automatic root cause | Add: anomaly-timing walk on the dependency map | A7 |
| D12 | Baselines on every signal | Add | A1 to A4 |
| D13 | Problem cards with impact | Have, extended | D2 |
| D14 | Capacity runway | Have, extended with slow-creep | A5 |
| D15 | Network errors and drops | Add as signals | A1 |
| D16 | Kubernetes workloads | Have | |
| D17 | SLO error budgets | Have (burn rates computed in `sentinel/slo.py`) but no alert fires on them. Add alerts | A6 |
| D18 | Real user monitoring, session replay | Skip: users are admins, apps are vendor UIs, replay records screens. Journeys cover "can a user do X" | |
| D19 | Mobile, serverless, browser JS | Skip: we run none | |
| D20 | Runtime app security | Skip: another team; CVE scan job already exists | |
| D21 | AI assistant | Have (Ask SENTINEL, AI log analysis), used in A8 | |

### 1.2 OpenSearch

| # | Feature | Verdict | Task |
|---|---|---|---|
| O1 | Full-text search with filters | Have | |
| O2 | Query language | Add (SENTINEL query language, compiled to parameterised ClickHouse SQL) | C1 |
| O3 | Field extraction | Add | C2 |
| O4 | Saved searches | Add | C3 |
| O5 | Field charts, top values | Add | C4 |
| O6 | Log alerts | Have a basic one (`kind: log` rules count lines with `search()`, capped at 1000 rows). Upgrade to real counts and the query language | C5 |
| O7 | Live tail | Add | C6 |
| O8 | Surrounding lines | Add | C7 |
| O9 | Log patterns | Have (Drain3 job), no view. Add a Patterns tab | C8 |
| O10 | Anomaly detection | Have after Part A | |
| O11 | Dashboards | Have (dashboard builder); log charts can be added | C4 |
| O12 | Trace analytics | Have | |
| O13 | Index lifecycle | Have (ClickHouse TTL) | |
| O14 | Notebooks | Skip: evidence packs already tell the story of a problem | |
| O15 | SIEM | Skip: another team | |

### 1.3 Claude's suggestions

| # | Feature | Task |
|---|---|---|
| S1 | "What changed?" panel on every anomaly | A8 |
| S2 | "Not an anomaly" feedback tunes thresholds | A9 |
| S3 | One entity page for app, component, host, DB, Avi VS, NAS | D3 |
| S4 | Estate health map on Home | D1 |
| S5 | Action templates per component type, behind approvals | D4 |
| S6 | Cardinality budget | E1 |

---

## 2. What exists today (read before starting)

- `sentinel/predict/baseline.py`: `fit_baseline(points)` (hour-of-week median and MAD, 168 buckets, raises `NotEnoughHistory` under 14 days), `score(baseline, at, value)` (robust z), `change_points(...)`.
- `sentinel/predict/anomaly.py`: `AnomalyDetector.check()` fires when |z| >= 4 for 3 windows of 5 minutes.
- `sentinel/jobs/predict_jobs.py`: `_pred_signals(ctx)` yields `(app_id, sig_name, expr)` from **pack signals only**. `_baselines` (daily 02:00 UTC), `_anomalies` (every 300 s) writes metrics `sentinel_anomaly_score` and `sentinel_anomaly` but **no alert fires on them** (no rule queries `sentinel_anomaly`). `_change_points` writes points only. `_log_patterns` (every 600 s) mines per app and stores `LogPatternRow` with `flag` (new or surging); **flags are not alerts**.
- `sentinel/alerts/engine.py`: `AlertEngine` evaluates `AlertRule`s (kinds threshold, absence, composite, log, check, journey_failure, baseline). One alert per rule; `component_id` comes from the rule scope. `_eval_log_rule` counts `len(store.search(q))` with limit 1000.
- `sentinel/stores/logs.py`: `LogQuery` (start, end, app, component, host, min_level, text, limit, components), `build_where`, ClickHouse table `otel_logs` with `ResourceAttributes` (`sentinel.app`, `sentinel.component`, `host.name`) and `LogAttributes` maps.
- `sentinel/forecast.py`: `slope_per_day`, `forecast`, `days_until_limit`. `sentinel/correlate/risks.py`: `runway_risks` (< 3 days).
- Gateway (`collect/templates/gateway.yaml.j2`) runs the PostgreSQL receiver and `sqlquery` with fixed queries from `collect/templates/db-queries/<engine>.yaml`, user `sentinel_ro`, password from env key `db_env_key(app, comp)`.
- Agents (`agent-linux.yaml.j2`, `agent-windows.yaml.j2`) already enable the hostmetrics `process` scraper for **every** process (cardinality risk, fixed in E1).
- Fix actions: `FixAction(id, title, type jenkins|winrm|ssh, target, risk)`, executors in `sentinel/actions/executors.py`.
- Migrations end at `0023_open_issues.py`. Plan 15 adds 0024 and 0025.

---

## Step 1. Anomaly foundation (Part A, tasks A1 to A4)

### A1. Signal catalogue: `backend/sentinel/predict/signals.py` (new)

```python
@dataclass(frozen=True)
class SignalSpec:
    id: str                      # "host.cpu", "url.total_time", "pack.<name>" ...
    family: Literal["slowness", "resource", "logs", "errors"]
    entity_kind: Literal["app", "component", "host", "url", "avi_vs", "db", "service", "process", "jvm"]
    expr: str | None             # MetricsQL returning one series per entity (uses `by (...)`)
    entity_label: str            # label that names the entity in the result, e.g. "host"
    app: str
    unit: str
    bad: Literal["up", "down", "both"]
    creep: bool = False          # also run the slow-creep detector (A2.3)
    limit: float | None = None   # for runway (e.g. 100 for %)

def catalogue(inv: Inventory, cfg: AnomalyConfig, switches) -> list[SignalSpec]: ...
```

Families and expressions (one expression per app per signal, `by` the entity, so one query returns every host):

| id | family | expression (sketch) | bad | creep |
|---|---|---|---|---|
| `pack.<name>` | from pack | existing pack expression | up | no |
| `host.cpu` | resource | `avg by (host) (system_cpu_utilization{sentinel_app="X"})` | up | yes |
| `host.mem` | resource | `max by (host) (system_memory_utilization{state="used",sentinel_app="X"})` | up | yes, limit 1 |
| `host.disk` | resource | `max by (host) (system_filesystem_utilization{sentinel_app="X"})` | up | yes, limit 1 |
| `host.disk_busy` | resource | rate of `system_disk_io_time` by host | up | no |
| `host.net_errors` | resource | rate of `system_network_errors` + `system_network_dropped` by host | up | no |
| `url.total_time` | slowness | url poller total time by `url` | up | no |
| `url.ttfb` | slowness | url poller TTFB by `url` | up | no |
| `avi.latency` | slowness | `avi_vs_*latency*` by `vs` (use the names written by `collect/pollers/avi.py`) | up | no |
| `avi.error_pct` | errors | `avi_vs_error_pct` by `vs` | up | no |
| `journey.step_time` | slowness | journey step duration by journey | up | no |
| `service.p95` | slowness | spanmetrics p95 by service (only when tracing is on for the app) | up | no |
| `db.mean_query_ms` | slowness | B3 metric `db_query_mean_ms` by db (top queries only) | up | no |
| `process.rss` | resource | B1 per-process RSS by host and process | up | yes |
| `jvm.heap_after_gc` | resource | B2 metric by node | up | yes |
| `jvm.gc_pct` | resource | B2 metric by node | up | no |
| `logs.errors` | logs | ClickHouse count (A4), not MetricsQL | up | no |
| `logs.error_ratio` | logs | ClickHouse (A4) | up | no |
| `logs.volume` | logs | ClickHouse (A4) | down | no |

Copy the exact metric names from the pollers and templates; do not guess them. A signal whose metric has no series is skipped (and readiness shows `no_data`).

Switches: the existing kind `signal` (`signal:<app>/<id>`) plus a new collector switch per family: `anomaly_slowness`, `anomaly_resource`, `anomaly_logs`, `anomaly_errors` in `ALL_COLLECTORS`.

### A2. Settings file: `inventory/anomaly.yaml` (new, optional)

Loaded with the inventory, same rules as `correlation.yaml` (a bad file keeps the last good copy, an error is shown on the Inventory page). Model in `sentinel/inventory/anomaly_config.py`:

```yaml
spike:   {z: 4.0, windows: 3}            # existing defaults
cold_start: {hours: 24, z: 5.0, windows: 3}
creep:   {pct_per_day: 5.0, min_days: 7}
silence: {pct_of_baseline: 20, minutes: 15}
agreement: {minutes: 10, min_signals: 2}
families: {slowness: true, resource: true, logs: true, errors: true}
overrides:                                # optional, per app or signal
  - {app: jenkins, signal: host.cpu, z: 5.0}
```

Defaults reproduce today's behaviour. Copy into `inventory-example/` and `inventory-demo/`, documented in `docs/inventory.md`.

### A3. Detectors: `backend/sentinel/predict/detectors.py` (new, pure functions)

```python
@dataclass
class Finding:
    detector: Literal["spike", "cold_start", "creep", "shift", "silence", "ratio"]
    score: float            # robust z, or % per day for creep
    at: datetime
    message: str            # plain sentence, e.g. "CPU 3.1x normal for a Monday 10:00"

def spike(baseline: Baseline, points, z: float, windows: int) -> Finding | None
def cold_start(history_24h, points, z: float, windows: int) -> Finding | None    # rolling median/MAD
def creep(points_28d, pct_per_day: float, min_days: int) -> Finding | None       # Theil-Sen slope (numpy), 7 d vs 28 d
def shift(points_1d) -> Finding | None                                            # wraps baseline.change_points
def silence(volume_points, baseline_level, pct: float, minutes: int) -> Finding | None
def agreement(findings_by_entity, minutes: int, min_signals: int) -> dict[str, int]   # entity -> confidence boost
```

`AnomalyDetector` keeps its streak state but calls `spike` / `cold_start`. Direction: a finding only counts when it is in the `bad` direction of the signal.

Tests `tests/predict/test_detectors.py` with synthetic series: a flat weekday series with one spike, a 2-day-old series (cold start), a linear 1 %/day and a 8 %/day growth (only the second fires), a step change, a volume drop to 10 % (silence) and a dip that recovers inside 15 minutes (no silence).

### A4. Store, job and alerts

**Migration `0024_anomalies.py`** and model `AnomalyRow` in `sentinel/predict/store.py`:

| column | type |
|---|---|
| id | text pk (`anom-<hash(app, signal, entity, started)>`) |
| app, signal, family, entity_kind, entity | text, indexed (app, started) |
| detector | text |
| started, last_seen, ended | timestamptz (ended null = open) |
| peak_score | float |
| confidence | text `low`, `medium`, `high` |
| message | text |
| verdict | text null (`not_anomaly` from A9) |
| verdict_by, verdict_at | text, timestamptz |
| explain | jsonb null (cache for A8) |

Add it to `retention.py` (default 90 days, closed rows only).

**Job changes in `sentinel/jobs/predict_jobs.py`:**

- `_baselines`: fit baselines for every catalogue signal with `creep` or `bad` set, per entity. Key `(app, signal, entity)`: add column `entity` to `BaselineRow` in migration 0024 (default `""` for existing rows). Batch: one range query per signal per app (it returns all entities). Skip entities with `NotEnoughHistory`.
- `_anomalies` (every 300 s): for each catalogue signal, one range query of the last 15 minutes; for each entity series pick `spike` (baseline exists) or `cold_start` (no baseline: read the last 24 h once and cache it in `ctx.state` for 1 hour). Then apply `agreement` across all findings of the same entity to set confidence (`low` one signal, `medium` 2, `high` 3 or more or spike score >= 8).
  Upsert `AnomalyRow`: open a row on the first finding, extend `last_seen` and `peak_score`, close it after 15 minutes without a finding.
  Keep writing `sentinel_anomaly_score` but **only for open anomalies** (labels app, signal, entity, family), to keep series down.
- New job `anomaly_creep` (every 3600 s): for signals with `creep: true`, a 28-day range at 1 h step, `creep()` per entity. Opens a `creep` anomaly (confidence `low`, family resource).
- `_change_points`: findings become `shift` anomalies through the same upsert.
- Register jobs in `jobs/registry.py`; add timeouts; update `tests/jobs/test_registry.py`.

**Alerts:** add `AlertEngine.sync_detected(source: str, items: list[DetectedItem], now)` in `alerts/engine.py`, where `DetectedItem(rule_id, component_id, severity, value, message)`.
It opens an alert for each new item, refreshes `last_value`, and resolves alerts of the same `source` that are no longer in the list. It applies the same maintenance-window, switch and flapping logic as `_step_rule` (reuse `_fire` and the resolve path; do not copy them).
- `rule_id` = `anomaly/<family>/<signal>`, `component_id` = the component that owns the entity (host → component through the inventory; url/avi/db → its component; else `app`).
- Severity: `warning`; `critical` when confidence is `high` and the family is slowness or errors.
- Only anomalies with confidence `medium` or higher become alerts by default (`anomaly.yaml` `alert_min_confidence`). `low` ones show in the Anomalies view only.
- Correlation already consumes alerts, so anomalies feed it with no extra code. Check that `correlate/engine.py` treats rule ids starting with `anomaly/` as normal alerts and add a test.

**Done when:** in stg_demo a CPU spike on one demo host creates one open anomaly row, one alert in the inbox, and the alert resolves 15 minutes after the series returns to normal. A maintenance window on that component stops the alert but not the anomaly row.

---

## Step 2. Log anomalies and slowness (Part A, tasks A4b to A6)

### A4b. Log anomalies

- **Counts from ClickHouse, not from `search()`:** add to the log store (`stores/logs.py` protocol, ClickHouse class, and `DemoLogStore`):

  ```python
  def counts(self, q: LogQuery, by: list[str], step_seconds: int) -> list[CountRow]
  # CountRow(bucket: datetime, key: tuple[str, ...], total: int, errors: int)
  ```

  One `SELECT toStartOfInterval(Timestamp, ...) , <by exprs>, count(), countIf(SeverityNumber >= 17) ... GROUP BY` query. `by` accepts `app`, `component`, `host` (mapped to the `ResourceAttributes` expressions already used in `facets`).
- New job `log_anomalies` (every 300 s) uses `counts` per app by component for the last 15 minutes and the same window over the last 7 days (for the baseline level). Signals `logs.errors` (spike on error count), `logs.error_ratio` (spike on errors / total, only when total >= 50), `logs.volume` (`silence`, only when the host agent is up, so a dead host is not reported twice).
- `_log_patterns`: mine per **app and component** (miner key `app/component`); `LogPatternRow` gains `component` (migration 0024). Flags `new` and `surging` become anomalies (family logs, signal `logs.pattern`, entity = component, message = template + count vs baseline). Add the flag `new_exception`: a new template that matches `(?i)(exception|error:|caused by|traceback)`; it gets confidence `medium` at once.
- Each log anomaly stores 3 sample lines (redacted with the existing redaction rules) in `explain.samples`.

Tests: `tests/predict/test_log_anomalies.py` with `DemoLogStore`: surge, new exception, error ratio, silence, and "host down → no silence anomaly".

### A5. Resource creep and runway

- `correlate/risks.py` `runway_risks`: also read open `creep` anomalies that have a `limit`. Use `forecast.days_until_limit` on the 7-day slope. Levels: `act` (< 3 days, today's rule) and `watch` (3 to 14 days). The At-risk tab and Home tile show the level.
- Test: a disk at 80 % growing 2 %/day shows `watch` (10 days); growing 8 %/day shows `act`.

### A6. Slowness extras

- **SLO burn job** `slo_burn` (every 300 s): use `sentinel/slo.py` `burn()` per app. Alert (through `sync_detected`, source `slo`) when both 1 h and 6 h burn rates exceed 14.4 (critical) or 6 (warning). Rule id `slo/<app>/burn`. Test in `tests/test_slo.py`.
- A slowness anomaly on an app with confidence >= medium triggers A7 at once (call the ranking from the anomalies job; store the result on the anomaly `explain.root`).

---

## Step 3. Deeper data (Part B and E1)

### B1. Processes and technology

- **Agents:** in both agent templates, keep the `process` scraper but add a processor `filter/process_top` that drops `process.*` metrics for processes not in the allow-list, and a `transform` that removes `process.pid` and `process.command_line` attributes (keep `process.executable.name`, `process.owner`). The allow-list is rendered from the app YAML (new field `AppFile.processes: list[str]`, default from the technology rules for the app's pack, for example `java` for Jenkins) plus `sentinel-probe` and `otelcol`. Measure the rendered config with the real `otelcol validate` (OTELCOL_BIN) as in earlier plans.
- **Technology rules:** `inventory/technologies.yaml` (example and demo copies) maps process names to a technology: `java`, `postgres`, `nginx`, `httpd`, `tomcat`, `node`, `python`, `dotnet`, `sqlservr`, `oracle`. `sentinel/discover/technology.py`: `detect(process_names: list[str], rules) -> list[str]`.
- **API:** `GET /api/hosts/{host}/processes`: per process CPU %, RSS, threads, open files or handles, with a 1-hour sparkline. Reads the agent metrics (`process_cpu_utilization`, `process_memory_usage`, `process_threads`, `process_open_file_descriptors` / `process_handles`; copy exact names from the otelcol version pinned in `deploy/versions.json`).
- **Views:** Host page tab **Processes**. Inventory "Discovered" panel lists technologies seen on hosts but not in YAML (`drift` kind `undeclared_technology`).
- Tests: technology detection; API with demo metrics; agent template render test asserting the filter and the absence of `process.pid`.

### B2. JVM metrics

- `AppFile.jvm: JvmConfig` (new model): `enabled: bool = False`, `mode: Literal["agent", "jmx"] = "agent"`, `components: list[str]` (default every server component), `jmx_port: int | None`, `secret: str | None` (JMX password, CyberArk).
- **agent mode:** `sentinel agents render-tracing --app X --metrics-only` writes the Java agent options with `otel.traces.exporter=none`, `otel.logs.exporter=none`, `otel.metrics.exporter=otlp`, `otel.instrumentation.runtime-telemetry.enabled=true` (check the option names against the pinned Java agent 2.27.0 docs and write the source URL in a comment).
- **jmx mode:** the host agent template adds a JMX block when `jvm.mode == "jmx"`. First check whether the pinned otelcol-contrib still ships `jmxreceiver` or whether the separate JMX scraper jar is needed. Pin whichever is used in `deploy/versions.json` with its SHA-256 (FILL when it cannot be fetched, like the Java agent).
- Signals `jvm.heap_after_gc`, `jvm.gc_pct`, `jvm.threads` added to the A1 catalogue only when `jvm.enabled`.
- **View:** App page tab **JVM** (heap used and limit, GC time %, threads, per node). Readiness source `jvm`.
- Tests: config model, render output, catalogue gating, view test.

### B3. Database top queries (PostgreSQL)

- New job `db_queries` (every 300 s, collector switch `db_queries`, timeout 120 s) in `sentinel/jobs/db_jobs.py`. For each `database` component with `engine: postgresql`: connect with psycopg as `sentinel_ro`, password from `get_secret(component.secret)` (the same secret the gateway uses), `connect_timeout=5`, `statement_timeout=10s`, read-only transaction.
- Query: `SELECT queryid, left(query, 500), calls, total_exec_time, rows, shared_blks_read FROM pg_stat_statements WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())`. If the view does not exist, mark readiness `not_configured` with the fix "DBA: enable pg_stat_statements".
- Keep the previous totals in `ctx.state`; store **deltas** (calls, total ms, mean ms, rows, blocks) for the top 50 by delta total time in a new PostgreSQL table `db_query_stats` (migration 0025: db component id, queryid, query text, bucket, deltas). A reset (counters went down) skips one interval. Retention 30 days in `retention.py`.
- Write metric `db_query_mean_ms{sentinel_app, component, queryid}` for the top 10 only (used by A1).
- **API** `GET /api/databases/{id}/queries?sort=total|mean|calls&range=24h`. **View:** Databases page tab **Top queries** with a 24 h sparkline per query and a "new in top 10" badge.
- Tests: delta logic (including counter reset) as pure functions; the job against the sandbox PG16 with `pg_stat_statements` loaded (set `shared_preload_libraries` in the test cluster); API and view tests.

### B4. Profile on demand

- New action type `profile` in `FixAction` (`type: Literal["jenkins", "winrm", "ssh", "profile"]`), with `target` = host and new field `process: str` (executable name).
- Runner: through the existing SSH or WinRM executor, runs async-profiler (`asprof -d 30 -f /tmp/sentinel-profile.html <pid>`; the pid is found by process name), copies the HTML back, stores it as an evidence file on the problem or alert, deletes the temp file. async-profiler version and SHA in `deploy/versions.json`; the agent bundle installs it only when an app lists a `profile` action.
- Same approval rules as other actions (`risk: normal`).
- Tests: command building and pid lookup (fake executor).

### B5. Internal apps tracing helper

- `sentinel agents render-tracing --app X --all-java-on-host HOST` for apps whose `category` is internal. It refuses vendor apps with a message that names the vendor check. Test both paths.

### E1. Cardinality budget

- `GET /api/platform/series`: reads VictoriaMetrics `/api/v1/status/tsdb` (top metric names by series) and groups them into families (host, process, jvm, db, anomaly, pack, other).
- Settings → Platform panel shows series per family against `SENTINEL_SERIES_BUDGET` (default 2 000 000) and warns at 80 %. Readiness gets a `series_budget` check.
- Test with a recorded tsdb status response.

---

## Step 4. Root cause, explanation, feedback, Anomalies view (A7 to A10)

### A7. Root cause from anomaly timing

- New `sentinel/correlate/rootcause.py`:

  ```python
  def rank(start_node: str, dep_map: DependencyMap, anomalies: list[AnomalyRow],
           changes: list[ChangeLike], window: timedelta) -> list[RankedCause]
  # RankedCause(node, score, first_anomaly_at, signals: list[str], change: str | None, evidence: str)
  ```

  Walk down the map from the app node (depth limit 4, the same node kinds as `inventory/depmap.py`). For each node take the anomalies of its entities in the window. Score = earliest start (minutes before the app's own anomaly, more = higher), peak score, number of agreeing signals, plus the existing change weight from `correlation.yaml`. Evidence is one sentence: "disk busy on bb-db-01 started 12:02, 6 minutes before Bitbucket p95 rose".
- `correlate/engine.py`: when a problem has anomaly alerts, add the top 3 ranked causes to its candidates (source `anomaly_timing`) with their evidence. Existing verdict tuning then calibrates the new source like the others.
- Tests: a chain app → host → NAS where the NAS anomaly is earliest ranks NAS first; a change on a host adds weight; nodes with no anomalies are not listed.

### A8. "What changed?" API

- `GET /api/anomalies/{id}/explain` (cached in `AnomalyRow.explain` for 10 minutes). Compares the anomaly window with the same window 7 days earlier, for the anomaly's entity and component:
  - top 5 new or surging log templates (from `LogPatternRow` and `counts`),
  - top 5 slowest URLs or DB queries (B3),
  - top 5 processes by CPU and RSS change (B1),
  - changes and deployments in the last 24 h (`changes_store`),
  - root cause list (A7),
  - an AI summary through `sentinel/ai` (send only templates, counts and names; the redaction rules apply; skip the AI part when the AI endpoint is not configured, and say so).
- Shown in the Alerts drawer, the Correlation view and the entity page.
- Tests: explain with demo data; AI off path; redaction of sample lines.

### A9. Feedback

- `POST /api/anomalies/{id}/verdict` body `{"verdict": "not_anomaly" | "real"}` (roles: operator and above; audit log entry).
- Three `not_anomaly` verdicts in 7 days for the same app + signal raise that signal's z threshold by 0.5 (cap +2.0), stored in the settings store section `anomaly_tuning`. `GET /api/anomalies/tuning` and a Reset button in Settings → Correlation tuning.
- Tests for the rule and the cap.

### A10. Anomalies view and Home tile

- `GET /api/anomalies?app=&family=&entity=&status=open|all&from=&to=` (follows the PROD/STG scope like other APIs).
- New view **Anomalies** (id `anomalies`, Investigate group): three swim-lanes (Logs, Slowness, Resource) on a time axis, a table below with filters, a drawer with the explain panel (A8) and the verdict buttons. Use the new-view checklist.
- Home tile **Abnormal now**: open anomalies ranked by confidence then score, max 8 rows.
- Tests: API filters, view test, Home tile test, e2e "spike → Anomalies view → explain → Not an anomaly".

---

## Step 5. Log analytics (Part C)

### C1. SENTINEL query language

- `backend/sentinel/logs/query.py` (new package `sentinel/logs/`): a hand-written tokenizer and recursive-descent parser (no new dependency), producing an AST, then `compile(ast, scope) -> (sql, params)`.
- Grammar:

  ```
  query    := filter? ("|" command)*
  filter   := term (("AND"|"OR")? term)*           # juxtaposition = AND
  term     := "-"? (field ":" value | "\"phrase\"" | word | "(" filter ")")
  value    := word | "\"phrase\"" | ">"|">="|"<"|"<=" number | word-with-*
  field    := app | component | host | level | message | trace_id | field.<name>
  command  := stats agg ("," agg)* ("by" key ("," key)*)?
            | top N key | rare N key | sort ("-")?key | fields key ("," key)* | head N
  agg      := count() | avg(key) | p95(key) | max(key) | min(key) | sum(key)
  key      := field | bin(<n>(s|m|h))
  ```

- Compilation rules: every user value becomes a ClickHouse parameter (`{p1:String}`), never text in the SQL. Field names are checked against the built-ins and `[A-Za-z0-9_.-]{1,64}` before use as a map key, also as a parameter (`LogAttributes[{k1:String}]`). Wildcards become `LIKE` with `%` and `_` escaped. Phrases use `positionCaseInsensitive`. The existing `build_where` scope (app, PROD/STG components) is always ANDed in.
- Limits: time range max 30 days, `max_execution_time=30`, `max_result_rows=10000`, `readonly=1` setting on every query, readers use `sentinel_ro`.
- API: `POST /api/logs/query` body `{q, from, to}` → `{kind: "lines"|"table"|"series", columns, rows}`. Errors return 400 with the position of the mistake.
- Logs view: one query box above the existing filters (filters write into the box), key autocomplete from `facets` and the field list (C2), the error shown under the box.
- Tests `tests/logs/test_query.py`: parse and compile for every construct; injection attempts (`'`, `;`, `--`, `}` in values and field names) stay parameters; unknown command → error position; the compiled SQL runs on the demo store (implement the same AST over `DemoLogStore` in Python so stg_demo works without ClickHouse).

### C2. Field extraction

- `AppFile.log_fields: list[LogField]` with `LogField(name, kind: json|kv|regex, source: str = "message", pattern: str | None, materialize: bool = False)`. The loader checks regex compiles and names are unique.
- Query time: `field.<name>` compiles to `JSONExtractString(Body, ...)`, `extract(Body, ...)` or a `kv` extraction, unless the field already exists in `LogAttributes` (prefer the attribute).
- `materialize: true`: `sentinel logs materialize --app X` (CLI, run by an admin) adds a materialised column to `otel_logs` with `ALTER TABLE ... ADD COLUMN IF NOT EXISTS ... MATERIALIZED`, logged in the audit log. Never automatic.
- Inventory page: "Test fields" box (paste a line, see the extracted fields) through `POST /api/logs/fields/test`.
- Tests: extraction compile, loader validation, test endpoint.

### C3. Saved searches

- Migration `0025` adds `saved_searches` (id, name, owner, query, range, shared bool, created, updated) next to `db_query_stats`.
- `GET/POST/PUT/DELETE /api/logs/saved` (owner or admin may change). Logs sidebar list; Ctrl+K quick search lists shared ones; share link `/logs?saved=<id>`.
- Tests for ownership rules and the link.

### C4. Charts and field panel

- When the query result is `series` or `table`, the Logs view shows a time chart, bar chart or table (switch above the result). Charts follow the existing chart component and theme tokens (no theme change).
- "Add to dashboard" creates a dashboard panel of a new type `log_query` (stores the query and range) in the dashboard builder.
- Field panel: click a field name → top 10 values and a sparkline (a `top 10 <field>` query underneath).
- Tests: view tests for each result kind; dashboard panel render.

### C5. Log alerts on the query language

- `AlertRule` (kind `log`): `query` may now be a SENTINEL query. `_eval_log_rule` compiles it with a `stats count()` command and reads the count from ClickHouse (no 1000-row cap). Old rules (plain text in `query`) keep working: plain text is a valid query.
- New optional rule fields `window_s` (default 300) and `compare: "last_week" | None` (fire when count > threshold × last week's count).
- Logs view: "Create alert from this search" drafts the YAML rule and shows it to copy into the app file (rules stay in YAML and go through review).
- Tests: old rule compatibility, compiled count, compare mode.

### C6. Live tail

- `GET /api/logs/tail?q=&after=<timestamp>&limit=500`. The Logs view polls every 2 seconds while "Live" is on; it stops after 15 minutes or when the tab is hidden (`document.visibilityState`). Test the stop rules with fake timers.

### C7. Surrounding lines

- `GET /api/logs/context?host=&component=&at=&before=50&after=50`. "Show context" on a line opens it with the line highlighted.

### C8. Patterns tab

- `GET /api/logs/patterns?app=&component=&from=&to=` from `LogPatternRow` plus counts. Logs view tab **Patterns**: template, count, vs baseline, first seen, flag; click filters the query by the template's fixed words.

### C9. Log ↔ trace links

- When a line has `TraceId`, show a link to `/traces/<id>`. Trace page lists its log lines (`trace_id:<id>` query). Add a ClickHouse data-skipping index on `TraceId` (bloom filter) in `pre-req/03-clickhouse-rhel` schema files, as an `ALTER ... ADD INDEX IF NOT EXISTS` step in `install-rhel.sh`, then `MATERIALIZE INDEX`.

---

## Step 6. God's view and management (Part D)

### D1. Estate map on Home

- `GET /api/estate/map`: apps with their components and shared items (from `depmap`), each with health status, open anomaly count and worst confidence, open problems.
- Home tile **Estate map**: one block per app, its components underneath, shared infra in a band at the bottom; fill = health, outline = anomaly. Click → entity page (D3). Next to it: **Abnormal now** (A10) and **At risk** (existing).
- Test API and tile.

### D2. Problem card

- Correlation view card adds: ranked causes (A7) with evidence, the anomalies timeline of the problem's nodes, the explain panel (A8) of the earliest anomaly, and suggested actions (D4) for the top cause. No new endpoint: extend `GET /api/correlation/{problem_id}`.

### D3. Entity page

- One layout component `frontend/src/shared/EntityPage.tsx` with tabs that show only when they apply: Overview (golden signals with baseline band from `BaselineRow`), Anomalies, Logs (pre-filled query), Traces, Processes (B1), JVM (B2), Top queries (B3), Changes, Incidents, Versions, Actions (D4), Dependencies (map centred on the entity).
- `AppPage`, `HostPage` and the database page move onto it; Avi VS and NAS share get pages at `/entity/avi/<id>` and `/entity/nas/<id>`. No existing tab is removed. API `GET /api/entity/{kind}/{id}` returns the header and which tabs apply.
- Tests: tab selection per kind, existing AppPage and HostPage tests still pass.

### D4. Action templates

- `inventory/action-templates.yaml`: templates per component kind and technology: `restart_windows_service`, `restart_systemd_unit`, `clear_temp`, `rotate_logs`, `thread_dump` (jcmd), `profile` (B4), `jenkins_quiet_down`, `avi_disable_pool_member` (risk normal + management approval always).
  Each template has `type` (winrm, ssh, jenkins), a script name under `inventory/actions/` (the folder `resolve_script` already allows), `params` with allowed patterns, and `risk`.
- App YAML: `fix_actions` entries may say `template: restart_systemd_unit` with `params: {unit: jenkins}`. The loader expands them into normal `FixAction`s and validates params against the patterns. Executors stay as they are; approvals stay as they are.
- Actions appear on the entity page and as suggestions on the problem card for the top cause.
- Tests: expansion, param validation (reject `;`, `&&`, path traversal), approval rules unchanged.

### D5. One search box

- Header Find asset: input starting with `?` opens `/logs?q=<rest>`. Test.

---

## Part F. Demo data, tests, docs and validation

### F1. stg_demo data (`sentinel/demo/`)

New `analysis_seed.py` with `seed_analysis` and `purge_analysis`, called by `demo seed/purge`:

- anomalies: a creeping disk on a demo Bitbucket host (`watch` runway), a slow Artifactory URL whose root cause is a demo DB (A7 ranking + top query), a Jenkins log surge with a new exception, a silence case, one `not_anomaly` verdict;
- demo series for processes (two hosts), JVM (two apps), `db_query_mean_ms`, anomaly scores;
- `db_query_stats` rows for two demo DBs; two saved searches (one shared); one log alert rule in `inventory-demo`;
- `anomaly.yaml`, `technologies.yaml`, `action-templates.yaml` in `inventory-demo/`.

All ids start with `demo-`; worker jobs skip `demo-*` rows as they do today.

### F2. Tests to add (summary)

`tests/predict/test_detectors.py`, `test_signals.py`, `test_log_anomalies.py`; `tests/alerts/test_sync_detected.py`; `tests/correlate/test_rootcause.py`, `test_risks.py` (watch level); `tests/logs/test_query.py`, `test_fields.py`, `test_saved.py`, `test_tail_context.py`; `tests/jobs/test_db_queries.py` (PG16 with pg_stat_statements); `tests/discovery/test_technology.py`; `tests/collect/` agent render tests (process filter, JVM jmx block); API tests for every new endpoint; vitest for every new view or tab; e2e: anomaly flow (A10), log query → save → alert draft, Home map → entity page → action. Plus `alembic check` clean on PG16 after 0024 and 0025.

Performance test in `tests/perf/`: the `_anomalies` pass over a generated catalogue of 1 950 hosts × 6 host signals finishes in under 60 s with a fake metrics client that returns batched series.

### F3. Docs

- `docs/inventory.md`: `anomaly.yaml`, `technologies.yaml`, `action-templates.yaml`, `processes`, `jvm`, `log_fields`, new rule fields.
- `docs/architecture.md` Part 1 and Part 2: anomaly engine, log query language, new jobs and tables.
- `docs/go-live-checklist.md`: prerequisites below.
- `docs/validation-test-plan.md` **Part 9** (real systems): V1 process metric names on Windows and RHEL from the pinned otelcol; V2 JVM metric names (agent 2.27.0) and JMX receiver or scraper availability; V3 `pg_stat_statements` access as `sentinel_ro` on each real DB; V4 `LogAttributes` keys in real logs and `TraceId` filled; V5 async-profiler on one real Java host; V6 anomaly job run time on the production inventory (< 60 s); V7 series budget after rollout of the process filter.
- Add a status section at the top of this plan when built (as in Plan 14).

---

## Order of work

| Step | Tasks | Why this order |
|---|---|---|
| 1 | A1, A2, A3, A4 | Core ask: anomalies on resource and slowness signals, as alerts |
| 2 | A4b, A5, A6 | Log anomalies, runway, SLO burn |
| 3 | B1, B3, E1, then B2, B4, B5 | Deeper signals; E1 before the process filter rollout |
| 4 | A7, A8, A9, A10 | Root cause, "what changed", feedback, Anomalies view |
| 5 | C1, C3, C8, C7, C6, then C2, C4, C5, C9 | Daily log search first |
| 6 | D1 to D5 | God's view pulls it together |
| all | F | Demo data and tests with each step |

Claude reviews after each step against this plan.

## Prerequisites for Praveen's team (go-live)

- DBAs: add `pg_stat_statements` to `shared_preload_libraries` (needs a restart), `CREATE EXTENSION pg_stat_statements` in each monitored DB, `GRANT pg_read_all_stats TO sentinel_ro`.
- App owners: per Java app, `jvm.mode` agent or jmx; for jmx, open the JMX port to the local agent only and put the password in CyberArk.
- Approvers: agree the action templates per app (D4).
- Allow 14 days of data for full seasonal baselines (cold start covers the first two weeks).
