# SENTINEL: what every part does

This guide explains every folder, file and function in plain language. Read **README.md** first for the big picture. Here you can look up any part by its folder.

A few words used below:

- **API endpoint**: a web address such as `/api/apps` that the screens call to get or change data.
- **Component**: one part of an app, for example a server, a database, a URL or an Avi virtual service.
- **Function**: a named piece of code that does one job. A **class** describes the shape of some data or groups related functions.
- **Status**: healthy, warning, critical, no data, maintenance or disabled.
- **Test**: code that checks other code works. Tests are listed by count, not one by one.

## Top level

| Path | What it is |
|---|---|
| `backend/` | Everything that runs on the server: the API, the background worker, the database migrations and the tests. |
| `frontend/` | The web UI, written in React and TypeScript and built with Vite. |
| `probe/` | A small Python program installed next to the OpenTelemetry agent on each server. It runs checks the agent cannot do and sends the results to the gateway. |
| `inventory-example/` | Example inventory: one YAML file per application plus `shared.yaml`. Copy this folder, fill in your real hosts and URLs, and point `SENTINEL_INVENTORY_DIR` at it. |
| `excel-dashboards-example/` | Example per-app Excel workbooks (`jenkins.xlsx`, `artifactory.xlsx`) for the App dashboards view (`SENTINEL_EXCEL_DASHBOARDS_DIR`). |
| `checks-example/` | Example custom check. Any Python file here that prints the standard JSON result becomes a check. |
| `config/` | Configuration templates: the environment file, the list of secret names, and the log redaction rules. |
| `deploy/` | Everything needed to install SENTINEL on the servers without internet access. |
| `docs/` | Guides for people: the production runbook, the inventory guide, the Excel dashboards guide and the go-live checklist. |
| `versions/` | End-of-life dates for operating systems and products, used by the Security & EOL screen. |
| `README.md` | What SENTINEL is, the tech stack, the architecture, and how to run and test it. |
| `Details.md` | This file. |
| `bitbucket-pipelines.yml` | The CI pipeline: runs every backend, frontend and browser test. |

## Backend (`backend/`)

Everything that runs on the server: the API, the background worker, the database migrations and the tests.

| File | What it is |
|---|---|
| `backend/pyproject.toml` | The backend's Python packages and test settings. |
| `backend/alembic.ini` | Settings for the database migration tool. |

### The SENTINEL package (`backend/sentinel/`)

Each heading is a folder. Under each file you see its public functions and classes. Functions in `api/` show the web address they answer.

#### `backend/sentinel/`

The Python package. `main.py` builds the web API, `worker.py` runs the background jobs, and every sub-folder is one area of the product.

- **`__init__.py`**: Marks this folder as a Python package.
- **`audit.py`**: Writes the audit log: who did what, to what, and when.
  - `AuditEvent` (class): Append-only audit log entry.
  - `ViewUsageRow` (class): Lightweight per-user UI view open tracking (throttled to 1/user/view/min).
  - `record()` (function): Append a new immutable audit event chained with SHA-256 and commit it.
  - `list_events()` (function): Return audit events newest first, optionally filtered by actor, action prefix and time range.
  - `export_audit_day()` (function): Write one UTC day of audit_events (with hash chain fields) to archive_dir/audit/daily/audit-YYYY-MM-DD.jsonl.gz.
- **`backup.py`**: Runs and checks the nightly backups.
  - `libpq_args()` (function): SQLAlchemy URL -> pg_dump connection arguments (no password).
  - `backup_postgres()` (function): Runs `pg_dump` to back up the SENTINEL database to the NAS.
  - `backup_victoria()` (function): vmbackup of this VM's VictoriaMetrics into backups/victoria/<site>/<stamp>.
- **`changes_store.py`**: Stores file and package changes that the probe sees on hosts.
  - `HostChangeRow` (class): Persisted host file change event from sentinel-probe.
  - `HostChange` (class): One change seen on a host (a file or package that changed).
  - `ingest_host_changes()` (function): Saves new host changes reported by the probe.
  - `list_recent_host_changes()` (function): Returns the most recent host changes, newest first.
- **`cli.py`**: Command-line tools for administrators (for example checking the setup or the inventory).
  - `main()` (function): Reads the command typed by the administrator and runs it.
- **`config.py`**: Every setting SENTINEL understands, with its default. Values come from `sentinel.env` or `SENTINEL_...` environment variables.
  - `Settings` (class): Application settings loaded from SENTINEL_* environment variables.
- **`db.py`**: Connects to PostgreSQL and hands each request its own database session.
  - `UtcDateTime` (class): Stores timezone-aware UTC datetimes and ensures UTC tzinfo on read (for SQLite).
  - `Base` (class): SQLAlchemy declarative base for SENTINEL models.
  - `pool_options()` (function): PostgreSQL pool settings from sentinel.env (SENTINEL_DB_POOL_*).
  - `make_engine()` (function): Create the engine.
  - `make_session_factory()` (function): Creates the database connection pool and session maker.
  - `get_session()` (function): FastAPI dependency yielding a database session.
- **`deploy_waves.py`**: Splits hosts into waves for a safe agent rollout.
  - `split_waves()` (function): Splits a list of hosts into rollout waves (a small first wave, then bigger ones).
- **`doctor.py`**: The self-check: tries every network connection SENTINEL needs and reports which ones work.
  - `Check` (class): Result of a single doctor check.
  - `run()` (function): Run all connectivity and integration health checks in parallel.
- **`drtests.py`**: DR and restore tests of our tools, from the optional ``inventory/dr-tests.yaml``.
  - `DrTest` (class): A data shape used in this file.
  - `DrTestFile` (class): A data shape used in this file.
  - `load_dr_tests()` (function): ``(file, path, error)`` with the tests of every ``dr-tests.yaml`` in ``dirs`` merged (the stg_demo folder has its own).
  - `dr_status()` (function): Latest test per app, with ``ok`` = a passed test within max_age_days that met its targets.
- **`envscope.py`**: Makes the PROD/STG toggle work. It reads which environment the browser asked for, keeps only that environment's apps, servers and clusters, and builds the filters that stop the other environment's metrics and logs from showing.
  - `allowed_environments()` (function): Environments people may switch between on this install.
  - `env_from_request()` (function): The environment for one request: the header when allowed, else the install's first one.
  - `EnvScopeMiddleware` (class): Pure ASGI middleware: sets ``current_env`` for each HTTP request.
  - `filter_inventory()` (function): A copy of ``inv`` holding only the items of ``env``.
  - `Scope` (class): What the current request may show, built from the (already filtered) inventory.
  - `combine_selectors()` (function): Join PromQL series selectors into one VictoriaMetrics ``or`` selector string.
  - `series_filter()` (function): VictoriaMetrics ``extra_filters`` that keep only this environment's series.
  - `sample_in_scope()` (function): For code that reads raw samples: does this series belong to the scope?
  - `fact_in_scope()` (function): A pack fact (version, licence) whose key may be a host or component of either env.
  - `request_scopes()` (function): (this environment's scope, the whole inventory's scope).
  - `request_scope()` (function): The Scope for the current request (everything when no environment is set).
  - `scoped_instant()` (function): ``metrics.instant`` limited to the scope's series (server-side when the client supports it).
  - `scoped_range()` (function): ``metrics.range`` limited to the scope's series (server-side when the client supports it).
- **`errors.py`**: Error types shared across the code.
  - `NotConfigured` (class): Raised when an external integration or poller is not configured.
- **`event_intake.py`**: Idempotency ledger for signed build/deploy/change events (table from migration 0028).
  - `IngestEventIdRow` (class): Idempotency ledger for signed webhook event intake (24h retention).
- **`fleet.py`**: Agent fleet: which hosts report, which are silent, which agent version they run.
  - `AgentRow` (class): Persisted fleet health state per host.
  - `AgentStatus` (class): One host's agent state: reporting, silent or never reported, and its version.
  - `load_pinned_agent_version()` (function): Reads which agent version every host should run.
  - `compute_fleet_states()` (function): Compute fleet state for every expected host and any unknown reporting host.
  - `upsert_fleet_rows()` (function): Saves the latest agent state for each host.
- **`flows.py`**: The list of every network connection (source, destination, port). It feeds both the self-check and `deploy/PORTS.md`.
  - `Flow` (class): Network flow required by SENTINEL.
  - `all_flows()` (function): Build the complete list of outbound and inbound flows from settings and inventory.
  - `render_ports_md()` (function): Render flows as a Markdown ports table.
- **`forecast.py`**: Capacity forecasting: fits a trend line and says how many days are left until a disk or resource is full.
  - `Forecast` (class): A capacity forecast: current use, trend and days until full.
  - `slope_per_day()` (function): Least-squares slope of (time, value) points, in value units per day.
  - `forecast()` (function): Linear trend forecast with confidence based on history span.
  - `days_until_limit()` (function): Days until the trend of (time, percent) points reaches ``limit``.
- **`http_security.py`**: Adds security headers to every web response.
  - `SecurityHeadersMiddleware` (class): Pure ASGI middleware that attaches standard HTTP security headers to every response.
- **`launch.py`**: Small start-up helper used by the Windows service wrappers.
  - `load_env_file()` (function): Parse KEY=VALUE lines from an env file into os.environ (process-local only).
  - `run_gateway()` (function): Start otelcol-contrib with gateway.yaml; secrets go into its environment only.
  - `run_victoriametrics()` (function): Start VictoriaMetrics; the auth password is passed by env flag, not on the command line.
  - `pick_targets()` (function): Which parts "all" starts, and notes on the ones it skips.
  - `run_all()` (function): Start each part as its own child process and keep them together.
  - `main()` (function): Starts the right SENTINEL process for the Windows service that called it.
- **`logging_setup.py`**: Sets up SENTINEL's own log files (JSON lines) and keeps noisy libraries quiet.
  - `JsonFormatter` (class): Structured JSON log formatter with service and request_id.
  - `configure_logging()` (function): Configure root logger with JSON stdout and optional rotating file handler.
  - `ApiMetricsCollector` (class): In-memory buffer of API request metrics flushed to VictoriaMetrics.
  - `RequestObservabilityMiddleware` (class): Pure ASGI middleware: propagate X-Request-ID, Server-Timing, Cache-Control, and API metrics.
  - `ApiMetricsFlusher` (class): Writes the API's own request metrics to VictoriaMetrics once a minute.
- **`main.py`**: Builds the FastAPI web application: loads the settings, connects to the stores, adds every API router, checks the setup at start and serves the built UI.
  - `StartupError` (class): Raised when production startup validation fails.
  - `check_startup()` (function): Return a list of configuration problems for the given settings.
  - `create_app()` (function): Create and configure the SENTINEL FastAPI application.
- **`maintenance.py`**: Maintenance windows: while one is active, alerts for its scope do not page anyone.
  - `MaintenanceWindow` (class): Scheduled or Change-derived maintenance window.
  - `MaintenanceWindowRow` (class): PostgreSQL storage for manual maintenance windows.
  - `is_in_maintenance()` (function): Return True if component_id is covered by any active maintenance window.
  - `active_windows()` (function): Return active manual and ServiceNow-change-derived maintenance windows.
- **`models.py`**: Shared database table definitions.
- **`net.py`**: Makes HTTP clients with verified TLS and your company CA bundle.
  - `tls_context()` (function): One SSL context for a CA bundle path and/or a client certificate.
  - `make_client()` (function): Create a synchronous httpx.Client with verified TLS.
- **`ratelimit.py`**: Per-user API rate limit (final plan C4).
  - `endpoint_group()` (function): ``heavy``, ``interactive`` or ``None`` (not limited).
  - `RateLimiter` (class): Holds the buckets.
  - `RateLimitMiddleware` (class): A data shape used in this file.
- **`readiness.py`**: Data readiness: for every data source, is it flowing, and if not, why not.
  - `SourceSpec` (class): A data shape used in this file.
  - `SourceState` (class): A data shape used in this file.
  - `views_map()` (function): view id -> source ids it needs.
  - `Evidence` (class): A data shape used in this file.
  - `gather_evidence()` (function): Ask the stores once for everything ``evaluate`` needs.
  - `secret_readable()` (function): True/False when the secret was (not) readable, None when no fetcher.
  - `evaluate()` (function): One state per (source, app) for the sources this inventory uses.
  - `summary()` (function): Counts by state and the worst state per view (for the sidebar and empty tiles).
  - `to_dicts()` (function): A helper used by the rest of this area.
  - `render_markdown()` (function): A helper used by the rest of this area.
  - `render_text()` (function): A helper used by the rest of this area.
- **`renewals.py`**: Renewal state of certificates, licences and credentials (table from migration 0027).
  - `RenewalRow` (class): Renewal lifecycle state for certificates, licences, and credentials.
- **`retention.py`**: Daily purge of old history in PostgreSQL.
  - `purge_old_history()` (function): Delete closed history older than the retention settings.
  - `close_stuck_runs()` (function): Mark fix runs that have said "running" for too long as failed.
- **`selfslo.py`**: SENTINEL's own service levels (final plan E5): measured values only, never made up.
  - `SelfSlo` (class): A data shape used in this file.
  - `vm_copy_gap()` (function): Percent difference of total series between the VictoriaMetrics nodes.
  - `compute()` (function): Build the SLO list.
- **`serve.py`**: Starts the production web server (HTTPS on port 8443 with your TLS certificate).
  - `build_uvicorn_kwargs()` (function): Build uvicorn.run keyword arguments, enforcing TLS in prod.
  - `main()` (function): Starts Uvicorn with HTTPS for production.
- **`settings_store.py`**: Saves settings changed in the UI to the database and hides secret values when they are shown.
  - `SettingRow` (class): Key-value settings stored in PostgreSQL.
  - `redact_settings()` (function): Returns the settings with secret values replaced by stars, safe to show on screen.
  - `load_all_settings()` (function): Reads every saved settings section from the database.
  - `save_section()` (function): Saves one settings section to the database.
- **`setup_check.py`**: Start-up checks that refuse unsafe settings in production (for example the fake directory or secrets in env variables).
  - `is_placeholder()` (function): True for a value still holding the shipped example text (FILL, example.internal, changeme).
  - `is_unfilled()` (function): True for a FILL-...
  - `all_placeholders()` (function): True when there is at least one value and every one is still an example value.
  - `app_not_set_up()` (function): An app whose API URL components are all example values: not filled in yet.
  - `Gap` (class): One missing or unsafe setting found by the start-up check.
  - `needed_secrets()` (function): Secret name -> what uses it.
  - `run()` (function): Runs every start-up check and returns the gaps found.
  - `check_action_secret_separation()` (function): Ensure fix-action secret references do not overlap any pack's read-only secret references (E2.2).
  - `blocking()` (function): Picks out the gaps that must stop production from starting.
  - `render()` (function): Turns the gaps into readable text for the log.
- **`sharedinfra.py`**: Shared infra that other teams own: which incidents on it hit our DevOps tools.
  - `aware()` (function): A helper used by the rest of this area.
  - `SharedIncident` (class): A data shape used in this file.
  - `problem_apps()` (function): App ids a problem affected.
  - `problem_root()` (function): The root to count a problem under: the operator's actual root when the root was rejected.
  - `problem_end()` (function): A helper used by the rest of this area.
  - `attribute()` (function): Incidents caused by shared items that hit our apps, newest first.
  - `summarise()` (function): Per shared id: incident count, P1 count, minutes, apps hit, last incident.
- **`signal_coverage.py`**: Golden-signal coverage: does each app's key-signal metric have data, and can it ever get some?
  - `metrics_in()` (function): Metric names a PromQL expression reads (label matchers, ranges and functions removed).
  - `producer_names()` (function): Metric names that appear as quoted strings in SENTINEL's collector code.
  - `is_produced()` (function): A helper used by the rest of this area.
  - `coverage()` (function): One row per enabled app and key signal.
  - `summary()` (function): A helper used by the rest of this area.
- **`slo.py`**: Service level objectives: error budget and burn-rate maths.
  - `SLO` (class): An SLO: the target percentage and the time window.
  - `burn()` (function): Compute SLO error budget remaining and fast/slow burn rates, excluding disabled time.
- **`smoke.py`**: A quick end-to-end check run after install or upgrade.
  - `SmokeCheck` (class): One step of the smoke check and its result.
  - `run_smoke()` (function): Run non-destructive post-deploy smoke checks against a live SENTINEL URL.
- **`subscriptions.py`**: Team subscriptions: people follow apps and get a daily email digest about them.
  - `SubscriptionRow` (class): One person following one app.
  - `get_subscription()` (function): A helper used by the rest of this area.
  - `set_subscription()` (function): Replace what ``username`` follows.
  - `recipients_by_email()` (function): ``{email: [apps]}`` over every subscriber (apps no longer in the inventory are left out).
  - `build_digest()` (function): Plain-text digest for the given apps.
- **`switches.py`**: The on/off and pause switches for every app, component, view, collector, job and rule.
  - `invalidate_switch_cache()` (function): Forget the cached admin switch entries (called after every save).
  - `SwitchState` (class): The resolved on/off state for one switch key.
  - `Switches` (class): Resolved switch states for the current request or worker tick.
  - `switches_for()` (function): Build a Switches resolver from inventory YAML and admin DB overrides.
  - `switches_for_request()` (function): Resolve and cache Switches on ``request.state`` for the duration of a request.
  - `save_switch()` (function): Persist an admin switch change and write an audit row.
- **`timeutil.py`**: Shared UTC ISO formatting and timestamp parsing helpers.
  - `iso_utc()` (function): Format a datetime or Unix epoch seconds as a UTC ISO-8601 string ending in ``Z``.
  - `parse_time()` (function): Parse an ISO-8601 string or datetime into a timezone-aware datetime (naive = UTC).
  - `parse_date_lenient()` (function): ISO-8601 first, then common written-out dates; timezone-aware (UTC).
- **`whatchanged.py`**: What changed for one app in a time window: one list from every change source SENTINEL has.
  - `what_changed()` (function): A helper used by the rest of this area.
- **`worker.py`**: The background worker. It runs each registered job on its timer, records when it ran and how often it failed, and keeps going if one job breaks.
  - `JobContext` (class): Shared context passed to every worker job.
  - `Job` (class): Scheduled background job.
  - `LeaderLock` (class): PostgreSQL advisory lock ensuring only one worker instance runs jobs.
  - `Scheduler` (class): Runs due jobs when the leader lock is held.
  - `main()` (function): Starts the background worker and keeps it running.

#### `backend/sentinel/actions/`

One-click fix actions: running a Jenkins job, a PowerShell command over WinRM or a shell command over SSH, after approval.

- **`__init__.py`**: Marks this folder as a Python package.
- **`executors.py`**: The three ways to run a fix: Jenkins job, WinRM (Windows) and SSH (Linux).
  - `ActionNotAllowed` (class): Raised when a fix action is not in YAML, not approved, or script path is invalid.
  - `jenkins_job_path()` (function): Turn a Jenkins folder/job target like ``ops/clear-workspace`` into ``job/ops/job/clear-workspace``.
  - `resolve_script()` (function): Resolve an allow-listed script strictly inside inventory_dir/actions/.
  - `JenkinsExecutor` (class): Trigger and poll a parameterized Jenkins job.
  - `WinRmExecutor` (class): Run an allow-listed script from inventory actions/ over WinRM.
  - `SshExecutor` (class): Run an allow-listed script from inventory actions/ over SSH.
- **`runner.py`**: Runs an approved fix action in the background and records its output and result.
  - `ActionRunRow` (class): Persisted execution record of an approved fix action.
  - `TooManyRuns` (class): Raised when a fix action hits the 3-runs-per-hour circuit breaker.
  - `ActionRun` (class): One run of a fix action: who ran it, the state and the output.
  - `ActionRunner` (class): Executes approved allow-listed fix actions with a 3/hour circuit breaker.
- **`verify.py`**: Recovery check after a fix action (final plan E2.1).
  - `pending_verify()` (function): The ``verify`` entry stored on the request when a run ends ``done``; None without ``verify:``.
  - `is_recovered()` (function): At least one series, and every value non-zero and a real number.
  - `check_pending()` (function): Check every pending recovery; returns (request_id, new state) for the ones that finished.

#### `backend/sentinel/ai/`

Talks to your internal AI API. It removes secrets and personal data from the text before sending, and refuses any host that is not on the allow-list.

- **`__init__.py`**: Marks this folder as a Python package.
- **`ask.py`**: Answers 'Ask SENTINEL' questions using current problems and inventory as context.
  - `AskAnswer` (class): The answer to an 'Ask SENTINEL' question.
  - `ask()` (function): Answer a question using at most 5 read-only tool calls with redacted outputs.
- **`client.py`**: The client for your internal AI API. It only calls allow-listed hosts and copes when the AI is down.
  - `AiUnavailable` (class): Raised when the internal AI API fails or times out.
  - `AiAnswer` (class): The AI's answer, plus whether the AI could be reached.
  - `AiClient` (class): Client for the internal OpenAI-compatible AI API with redaction, truncation, and audit.
- **`prompts.py`**: The instruction texts sent to the AI.
- **`redact.py`**: Removes secrets and personal data from text before it goes to the AI.
  - `redact()` (function): Mask secrets, keys, credentials, emails, IPs, domain users, DNs, and hostnames.

#### `backend/sentinel/alerts/`

Alert rules and the engine that checks them every minute.

- **`__init__.py`**: Marks this folder as a Python package.
- **`engine.py`**: The alert engine: every minute it checks each rule against metrics or logs, opens new alerts and closes ones that recovered.
  - `Alert` (class): Firing or resolved alert instance.
  - `DetectedItem` (class): Alertable item emitted by anomaly / SLO-burn / log detectors.
  - `AlertRow` (class): PostgreSQL storage for alert history.
  - `AlertEngine` (class): Evaluates alert rules every 60s with pending/resolving/flapping state machine.
- **`expiry_ladder.py`**: Expiry ladder helper for certificates, licences, and credentials (Plan 19 Step 10).
  - `expiry_step_and_severity()` (function): Return ``(threshold_crossed, severity, should_page)`` for ``days_left``.
- **`notify.py`**: Email delivery for alerts, manager notices and reports.
  - `send_email()` (function): Send one email.
  - `send()` (function): Send an alert notification email (and a ChatOps card for critical alerts).
- **`routing.py`**: Owner-group alert routing and runbook URL resolution.
  - `recipients_for()` (function): Combine `rule.notify` with the owning team's emails from `teams.yaml`, preserving order.
  - `resolve_runbook()` (function): Resolve runbook URL by precedence: rule > component > app > team.
- **`rules.py`**: The shape of an alert rule.
  - `AlertRule` (class): Alert rule definition.
  - `AlertRuleRow` (class): PostgreSQL storage for alert rules.

#### `backend/sentinel/api/`

The web API. Each file is one group of `/api/...` addresses that the screens call. FastAPI turns each decorated function into an endpoint.

- **`__init__.py`**: Marks this folder as a Python package.
- **`actions.py`**: Fix actions: the catalogue, asking for a fix, and running an approved one.
  - `list_action_catalogue()` answers `GET /api/actions/catalogue`: List enabled fix actions declared on enabled components.
  - `FixRequestBody` (class): What a fix request sends: the component and the action.
  - `request_fix()` answers `POST /api/actions/request`: Creates or runs data for the screen at this address.
  - `reset_breaker()` answers `POST /api/actions/breaker/reset`: Admin only: clear the three-runs-per-hour limit for one fix on one component.
  - `run_fix()` answers `POST /api/actions/{request_id}/run`: Creates or runs data for the screen at this address.
  - `get_run()` answers `GET /api/actions/runs/{run_id}`: Reads data for the screen at this address.
- **`ai_usage.py`**: AI usage endpoint (GET /api/apps/{app_id}/ai-usage).
  - `compute_estimated_cost()` (function): Return ``(estimated_cost, reason)`` without fabricating missing data.
  - `get_app_ai_usage()` answers `GET /api/apps/{app_id}/ai-usage`: Return AI usage metrics for an application without fabricating values.
- **`alerts.py`**: Alert rules: list the built-in and custom rules, add, change or delete a custom rule.
  - `AlertRuleBody` (class): A custom alert rule from the 'Add rule' form, checked field by field.
  - `list_rules()` answers `GET /api/alerts/rules`: Reads data for the screen at this address.
  - `create_rule()` answers `POST /api/alerts/rules`: Creates or runs data for the screen at this address.
  - `backtest_alert_rule()` answers `POST /api/alerts/rules/backtest`: Simulate a threshold alert rule over the last 7 days in VictoriaMetrics (Step 7 / C4).
- **`anomalies.py`**: Anomalies API: list, explain ("What changed?"), verdict tuning (Step 4 / A8–A10).
  - `list_anomalies()` answers `GET /api/anomalies`: Reads data for the screen at this address.
  - `get_tuning()` answers `GET /api/anomalies/tuning`: Reads data for the screen at this address.
  - `reset_tuning()` answers `POST /api/anomalies/tuning/reset`: Creates or runs data for the screen at this address.
  - `explain_anomaly()` answers `GET /api/anomalies/{anomaly_id}/explain`: Reads data for the screen at this address.
  - `VerdictBody` (class): A data shape used in this file.
  - `set_verdict()` answers `POST /api/anomalies/{anomaly_id}/verdict`: Creates or runs data for the screen at this address.
- **`app_map.py`**: API endpoints for per-application dependency maps and the estate-wide graph.
  - `get_app_map()` answers `GET /api/apps/{app_id}/map`: Reads data for the screen at this address.
  - `get_estate_graph()` answers `GET /api/estate/graph`: Reads data for the screen at this address.
- **`approvals.py`**: Approvals: the requests waiting for an operator or manager, and the approve, reject and emergency buttons.
  - `ActionBody` (class): An approve or reject click, with an optional comment.
  - `list_requests()` answers `GET /api/approvals`: Reads data for the screen at this address.
  - `apply_approve()` (function): Approve with every policy rule (business hours, dual approval, manager notice) and send the ServiceNow incidents once fully approved.
  - `apply_reject()` (function): Reject a request (operator or above).
  - `approve_request()` answers `POST /api/approvals/{req_id}/approve`: Creates or runs data for the screen at this address.
  - `reject_request()` answers `POST /api/approvals/{req_id}/reject`: Creates or runs data for the screen at this address.
  - `override_request()` answers `POST /api/approvals/{req_id}/override`: Creates or runs data for the screen at this address.
- **`apps.py`**: Applications: the list of apps with their status, and each app page (components, node groups, signals, logs, changes).
  - `app_counts()` (function): Latest size counts per app: {app: [{key, label, value, updated_at}]}.
  - `list_apps()` answers `GET /api/apps`: Reads data for the screen at this address.
  - `get_app()` answers `GET /api/apps/{app_id}`: Reads data for the screen at this address.
  - `get_app_key_signals()` answers `GET /api/apps/{app_id}/key`: Reads data for the screen at this address.
  - `get_app_group()` answers `GET /api/apps/{app_id}/groups/{group_id}`: Reads data for the screen at this address.
  - `get_component_detail()` answers `GET /api/apps/{app_id}/components/{comp_id}`: Detailed metrics, time-series, and host links for a single component.
- **`ask.py`**: Ask SENTINEL: sends your question and the current context to the internal AI.
  - `AskBody` (class): The question typed into Ask SENTINEL.
  - `post_ask()` answers `POST /api/ask`: Creates or runs data for the screen at this address.
- **`audit.py`**: The audit log, with filters by person, action and time.
  - `ViewUsageBody` (class): A data shape used in this file.
  - `get_audit()` answers `GET /api/audit`: Reads data for the screen at this address.
  - `record_view_usage()` answers `POST /api/audit/view`: Record a throttled view open event for adoption & usage analytics.
  - `get_view_usage()` answers `GET /api/audit/usage`: Aggregate view opens by view, by user, and by (user, view).
- **`auth.py`**: Sign in, sign out, and 'who am I'.
  - `LoginFailureRow` (class): Shared sign-in failure log for rate limiting across instances.
  - `LoginBody` (class): What the sign-in form sends: user name and password.
  - `login()` answers `POST /api/auth/login`: Creates or runs data for the screen at this address.
  - `sign_in_methods()` answers `GET /api/auth/methods`: What the login page offers (no sign-in needed).
  - `sso_start()` answers `GET /api/auth/sso/start`: Reads data for the screen at this address.
  - `sso_callback()` answers `GET /api/auth/sso/callback`: Reads data for the screen at this address.
  - `me()` answers `GET /api/auth/me`: Reads data for the screen at this address.
  - `logout()` answers `POST /api/auth/logout`: Creates or runs data for the screen at this address.
- **`avi_nas.py`**: Avi virtual services and NAS shares (used by Network edge and Storage).
  - `get_avi_nas()` answers `GET /api/avi-nas`: Reads data for the screen at this address.
- **`cache.py`**: Helper code for this area.
  - `invalidate_view_cache()` (function): Clear cached GET responses (all keys when ``prefixes`` is None, else matching URL paths).
  - `cached_view()` (function): Decorator for read-only GET endpoints.
  - `prefixes_for_write()` (function): A helper used by the rest of this area.
  - `CacheInvalidationMiddleware` (class): Pure ASGI middleware: clear the matching view-cache keys after a 2xx write.
- **`capacity.py`**: Capacity forecasts: days left until disks and resources are full.
  - `order_capacity_items()` (function): Order capacity forecast items by soonest hits_limit_at, with None last.
  - `capacity_items()` (function): Forecast disk, memory and CPU use per host (and mount) from the last 7 days.
  - `get_capacity()` answers `GET /api/capacity`: Reads data for the screen at this address.
- **`changes.py`**: Changes: ServiceNow change requests and host changes, past and upcoming.
  - `list_changes()` answers `GET /api/changes`: Reads data for the screen at this address.
  - `get_change_impact()` answers `GET /api/changes/{number}/impact`: Compare +-60m metrics and new log templates around a ServiceNow change (Plan 16 B4).
- **`chatops.py`**: Signed ChatOps callback endpoint (POST /api/chatops/callback).
  - `chatops_callback()` answers `POST /api/chatops/callback`: Verify the Slack/Teams signature, map the AD role, run the action, update the card.
- **`checks.py`**: Health checks: URL checks and custom check results.
  - `list_checks()` answers `GET /api/checks`: Reads data for the screen at this address.
- **`correlation.py`**: Correlation view: how one problem runs from apps through components down to servers, VIPs, NAS and shared items.
  - `get_tuning()` answers `GET /api/correlation/tuning`: How often each kind of evidence pointed at the real root, and suggested weights.
  - `get_correlation_by_app()` answers `GET /api/correlation/by-app/{app_id}`: Reads data for the screen at this address.
  - `get_correlation()` answers `GET /api/correlation/{problem_id}`: Reads data for the screen at this address.
- **`dashboards.py`**: Your own dashboards: list, create, change and delete them.
  - `PanelSpec` (class): One dashboard panel: title, queries, kind (line, stat or table) and unit.
  - `DashboardBody` (class): What is saved for a dashboard: title, shared or not, and up to 30 panels.
  - `DashboardRow` (class): The database table that holds dashboards.
  - `list_dashboards()` answers `GET /api/dashboards`: Reads data for the screen at this address.
  - `create_dashboard()` answers `POST /api/dashboards`: Creates or runs data for the screen at this address.
  - `update_dashboard()` answers `PUT /api/dashboards/{dash_id}`: Replaces data for the screen at this address.
- **`databases.py`**: Databases: the list, and each database's connections, cache hit, locks, slow queries and backups.
  - `list_databases()` answers `GET /api/databases`: Reads data for the screen at this address.
  - `get_database_queries()` answers `GET /api/databases/{db_id:path}/queries`: Top PostgreSQL queries from db_query_stats with 24h sparklines.
  - `get_database()` answers `GET /api/databases/{db_id:path}`: Reads data for the screen at this address.
- **`dynatrace.py`**: ``GET /api/dynatrace/problems``: open Dynatrace problems (optional feed, filled by sync_dynatrace).
  - `get_problems()` answers `GET /api/dynatrace/problems`: Reads data for the screen at this address.
- **`errors.py`**: One error body for every handled API error (final plan C4).
  - `error_body()` (function): A helper used by the rest of this area.
  - `install_error_handlers()` (function): A helper used by the rest of this area.
- **`estate.py`**: Estate-wide overview API (GET /api/estate).
  - `get_estate()` answers `GET /api/estate`: Reads data for the screen at this address.
  - `get_estate_map()` answers `GET /api/estate/map`: God's View estate map: apps, components, shared infra, health, open anomalies & problems.
  - `get_entity_summary()` answers `GET /api/estate/{kind}/{entity_id:path}`: Header & applicable tabs for unified EntityPage (app, host, database, avi, nas, component).
- **`excel_dash.py`**: API endpoints for per-app Excel dashboards.
  - `list_excel_dashboards()` answers `GET /api/excel-dashboards`: Reads data for the screen at this address.
  - `get_excel_stats()` answers `GET /api/excel-dashboards/stats`: Aggregate summary statistics across all uploaded per-app Excel dashboards.
  - `upload_excel_dashboard()` answers `POST /api/excel-dashboards/upload`: Stream a per-app .xlsx workbook to disk and queue background Parquet conversion.
  - `get_excel_dashboard_status()` answers `GET /api/excel-dashboards/{app_id}/status`: Reads data for the screen at this address.
  - `get_excel_dashboard()` answers `GET /api/excel-dashboards/{app_id}`: Reads data for the screen at this address.
- **`explain.py`**: 'Explain this' for a problem or component, written by the internal AI from the evidence.
  - `ExplainBody` (class): What to explain: a problem or a component.
  - `explain()` answers `POST /api/explain`: Creates or runs data for the screen at this address.
- **`fleet.py`**: Agent fleet health API (GET /api/fleet).
  - `get_fleet()` answers `GET /api/fleet`: Reads data for the screen at this address.
- **`golden_path.py`**: Golden paths: the ordered delivery chains from inventory/golden-path.yaml, with live status.
  - `golden_path_payload()` (function): ``{"configured": bool, "paths": [...]}``; each step carries the app's name, category and status.
  - `get_golden_path()` answers `GET /api/golden-path`: Reads data for the screen at this address.
- **`guardrails.py`**: API guardrails: query window checks, token-bucket rate limit, audit hash chain, and webhook HMAC.
  - `validate_query_window()` (function): Raise ``ValueError`` if a metric/log query range or point count exceeds guardrails.
  - `TokenBucket` (class): Thread-safe in-process token bucket (per-user, per-endpoint group).
  - `compute_audit_hash()` (function): Compute SHA-256 chain hash for an audit log row.
  - `verify_audit_chain()` (function): Verify sequential tamper-evidence of audit rows carrying ``prev_hash`` and ``row_hash``.
  - `verify_webhook_hmac()` (function): Verify HMAC-SHA256 webhook signature (``ts.body``) with replay window check.
- **`health.py`**: Health of SENTINEL itself (`/api/health`), used by the Avi VIP and the smoke check.
  - `get_health()` answers `GET /api/health`: Reads data for the screen at this address.
- **`history.py`**: Past incidents that look like a current problem.
  - `list_history()` answers `GET /api/history`: Reads data for the screen at this address.
- **`hosts.py`**: Hosts: the list and each host page (CPU, memory, disks, JVM, processes).
  - `cpu_busy_by_host_and_core()` (function): Busy percent per host and core.
  - `mem_used_by_host()` (function): Used memory percent per host (the ``used`` state when the metric is split by state).
  - `list_hosts()` answers `GET /api/hosts`: Reads data for the screen at this address.
  - `get_host_processes()` answers `GET /api/hosts/{host}/processes`: Per-process CPU, RSS memory, threads, and open files/handles with 1h sparkline.
  - `get_host()` answers `GET /api/hosts/{host}`: Reads data for the screen at this address.
- **`inbox.py`**: Alerts inbox (open alerts) and the on-call Excel template.
  - `InboxItem` (class): One alert in the inbox, with acknowledge, snooze and escalation state.
  - `check_escalations()` (function): Escalate unacknowledged, unsnoozed critical items once they are ``after`` old.
  - `download_template()` answers `GET /api/oncall/template`: Reads data for the screen at this address.
  - `list_inbox()` answers `GET /api/inbox`: Reads data for the screen at this address.
  - `acknowledge_alert()` answers `POST /api/inbox/{alert_id}/ack`: Take ownership of an open alert.
  - `mark_alert_noise()` answers `POST /api/inbox/{alert_id}/noise`: Mark or unmark an alert as noise (feeds Leadership alert precision %).
  - `get_current_oncall()` answers `GET /api/oncall/current`: Reads data for the screen at this address.
  - `upload_rota()` answers `POST /api/oncall/rota`: Upload the on-call rota (the downloaded template filled in) as the raw request body.
- **`infra.py`**: Infrastructure health overview endpoint (Linux, Windows, DBs, K8s, Avi VIPs, NAS).
  - `app_id_for_pack()` (function): First app in the (env-filtered) inventory that uses ``pack``, so screens don't hard-code app ids.
  - `infra_overview()` answers `GET /api/infra/overview`: Reads data for the screen at this address.
  - `infra_catalog()` answers `GET /api/infra/catalog`: Global no-dead-ends catalog of all apps, product packs, components, and hosts.
  - `infra_console_overview()` answers `GET /api/infra/console-overview`: Platform overview matching Console overview (KPIs, delivery chain, grouped sparklines, region health).
  - `infra_geo_replication()` answers `GET /api/infra/geo/{app_id}`: Regional primary/mirror status and replication lag series for multi-region apps.
- **`ingest.py`**: SBOM ingest endpoint (POST /api/ingest/sbom).
  - `require_ingest_token()` (function): Accept only a valid ingest token (agents, probes and the rollout tools).
  - `fleet_state()` answers `GET /api/ingest/fleet-state/{host}`: State of one host for the rollout tools' "wait until reporting" step.
  - `ingest_sbom()` answers `POST /api/ingest/sbom`: Creates or runs data for the screen at this address.
  - `ingest_connections()` answers `POST /api/ingest/connections`: Established TCP connections of one host (sentinel-probe), stored as discovered links.
- **`ingest_events.py`**: Signed build/deploy/change event intake (HMAC, idempotent by X-Sentinel-Event-Id).
  - `IngestEventBody` (class): A data shape used in this file.
  - `ingest_signed_event()` answers `POST /api/ingest/events`: Creates or runs data for the screen at this address.
- **`inventory.py`**: Inventory status and the 'Reload now' button.
  - `reload_inventory()` answers `POST /api/inventory/reload`: Creates or runs data for the screen at this address.
  - `get_dependency_map()` answers `GET /api/inventory/map`: The dependency map: apps, components, servers, Avi VIPs, NAS exports and the links between them.
  - `get_drift()` answers `GET /api/inventory/drift`: Where discovery and agents disagree with the YAML and hosts files.
- **`inventory_view.py`**: The inventory screen: which YAML files were loaded and any errors in them.
  - `list_inventory_files()` answers `GET /api/inventory/files`: Reads data for the screen at this address.
  - `get_inventory_file()` answers `GET /api/inventory/files/{app_id}`: Reads data for the screen at this address.
- **`issues.py`**: ``GET /api/issues``: open Jira and GitHub issues per app (filled by the sync_issues job).
  - `priority_rank()` (function): 0 = most urgent ...
  - `get_issues()` answers `GET /api/issues`: Reads data for the screen at this address.
- **`jenkins_ops.py`**: Jenkins operations screen API (GET /api/apps/jenkins/ops).
  - `get_jenkins_ops()` answers `GET /api/apps/jenkins/ops`: Reads data for the screen at this address.
- **`journeys.py`**: Synthetic journeys: their latest runs and steps.
  - `get_journey_screenshot()` answers `GET /api/journeys/shot/{run_id}/{step_id}`: Reads data for the screen at this address.
  - `get_journeys()` answers `GET /api/journeys/{app_id}`: Last run of each golden journey of the app, with the failed step of each failed run.
- **`kubernetes.py`**: Kubernetes screens: clusters (from app files and `shared.yaml`), then namespaces, workloads and pods.
  - `list_clusters()` answers `GET /api/kubernetes`: Reads data for the screen at this address.
  - `get_cluster_detail()` answers `GET /api/kubernetes/{cluster}`: Reads data for the screen at this address.
  - `get_namespace_detail()` answers `GET /api/kubernetes/{cluster}/namespaces/{ns}`: Reads data for the screen at this address.
  - `get_workload_detail()` answers `GET /api/kubernetes/{cluster}/namespaces/{ns}/workloads/{name}`: Reads data for the screen at this address.
- **`leadership.py`**: ``GET /api/leadership``: one page for the DevOps leadership on our tools.
  - `leadership_report()` (function): A helper used by the rest of this area.
  - `get_leadership()` answers `GET /api/leadership`: Reads data for the screen at this address.
- **`licences.py`**: Certificates and licences that expire soon.
  - `get_licences()` answers `GET /api/licences`: Reads data for the screen at this address.
  - `licence_data()` (function): Licences (pack facts) and certificate expiry (metrics) in the request's scope.
  - `credential_list()` (function): One row per credential from the inventory `credentials:` blocks (job credential_expiry).
  - `certificate_list()` (function): Every certificate in scope once (same fingerprint = same certificate), soonest expiry first.
- **`logs.py`**: Log search: matching lines, facets and the volume chart (reads ClickHouse).
  - `search_logs()` answers `GET /api/logs`: Reads data for the screen at this address.
  - `log_volume()` answers `GET /api/logs/volume`: Matching lines per time bucket (about 60 buckets over the range).
  - `log_facets()` answers `GET /api/logs/facets`: Top values of app, component, host and level among the matching lines.
  - `LogQueryBody` (class): A data shape used in this file.
  - `run_log_query()` answers `POST /api/logs/query`: Creates or runs data for the screen at this address.
  - `SavedSearchBody` (class): A data shape used in this file.
  - `list_saved_searches()` answers `GET /api/logs/saved`: Reads data for the screen at this address.
  - `create_saved_search()` answers `POST /api/logs/saved`: Creates or runs data for the screen at this address.
  - `update_saved_search()` answers `PUT /api/logs/saved/{search_id}`: Replaces data for the screen at this address.
  - `delete_saved_search()` answers `DELETE /api/logs/saved/{search_id}`: Deletes data for the screen at this address.
  - `tail_logs()` answers `GET /api/logs/tail`: New lines since ``after`` (the newest line on screen), with the same filters as the search.
  - `log_context()` answers `GET /api/logs/context`: Reads data for the screen at this address.
  - `list_log_patterns()` answers `GET /api/logs/patterns`: Reads data for the screen at this address.
  - `FieldTestBody` (class): A data shape used in this file.
  - `test_log_fields()` answers `POST /api/logs/fields/test`: Creates or runs data for the screen at this address.
  - `LogMetricRuleBody` (class): A data shape used in this file.
  - `list_log_metric_rules()` answers `GET /api/logs/rules`: Reads data for the screen at this address.
  - `upsert_log_metric_rule()` answers `POST /api/logs/rules`: Creates or runs data for the screen at this address.
- **`maintenance.py`**: Maintenance windows: list, create and end them.
  - `MaintenanceBody` (class): What the 'New window' form sends: scope, start, end and reason.
  - `list_windows()` answers `GET /api/maintenance`: Reads data for the screen at this address.
  - `create_window()` answers `POST /api/maintenance`: Creates or runs data for the screen at this address.
- **`management.py`**: Management summary: incidents, changes, availability and repair time per app for the last 7 to 30 days.
  - `compute_management_summary()` (function): Works out one app's row on the Management summary (incidents, changes, MTTR, availability).
  - `get_management()` answers `GET /api/management`: Reads data for the screen at this address.
  - `get_missed()` answers `GET /api/management/missed`: ServiceNow incidents on monitored CIs that SENTINEL had no problem for (daily check).
- **`metrics_explorer.py`**: Metrics explorer: metric-name suggestions and PromQL queries over a time range.
  - `metric_names()` answers `GET /api/metrics/names`: Reads data for the screen at this address.
  - `query_metrics()` answers `GET /api/metrics/query`: Reads data for the screen at this address.
- **`network_paths.py`**: Network paths of one app, worked out from the inventory (final plan D1).
  - `get_app_network_paths()` answers `GET /api/apps/{app_id}/network-paths`: Reads data for the screen at this address.
- **`platform.py`**: Platform health: are SENTINEL's own stores up, how the background jobs are doing, and the collector list.
  - `get_collectors()` answers `GET /api/collectors`: Reads data for the screen at this address.
  - `get_platform()` answers `GET /api/platform`: Reads data for the screen at this address.
  - `get_platform_slos()` answers `GET /api/platform/slos`: SENTINEL's own service levels, measured (final plan E5).
  - `get_doctor()` answers `GET /api/platform/doctor`: Reads data for the screen at this address.
  - `get_series_budget()` answers `GET /api/platform/series`: Reads data for the screen at this address.
  - `validate_collector_config()` answers `POST /api/collectors/config/validate`: Validate an OTel collector YAML snippet before wave rollout (Step 7 / C2).
  - `plan_collector_rollout()` answers `POST /api/collectors/rollout`: Split an app's hosts into canary/rollout waves using deploy_waves (Step 7 / C2).
- **`probes.py`**: Receives check results and SBOMs sent by the probe on each host.
  - `livez()` answers `GET /livez`: Reads data for the screen at this address.
  - `readyz()` answers `GET /readyz`: Reads data for the screen at this address.
- **`problems.py`**: Problems: open problems with root cause and evidence, and the confirm or reject verdict.
  - `problem_priority()` (function): P1 when a problem hits more than one app, else P2 (the Home tile and Problems filter use this).
  - `VerdictBody` (class): A person's verdict on a problem: confirmed or rejected.
  - `list_problems()` answers `GET /api/problems`: Reads data for the screen at this address.
  - `set_verdict()` answers `POST /api/problems/{prob_id}/verdict`: Creates or runs data for the screen at this address.
  - `get_evidence()` answers `GET /api/problems/{prob_id}/evidence`: Reads data for the screen at this address.
  - `get_similar()` answers `GET /api/problems/{prob_id}/similar`: Past closed problems most like this one: same component or layer, matching alerts, similar symptoms.
  - `export_problem_pir()` answers `GET /api/problems/{prob_id}/pir`: Generate a structured Markdown Post-Incident Review draft for a problem (Step 8 / D4).
- **`readiness.py`**: GET /api/readiness: is each data source flowing, and if not, why not.
  - `get_readiness()` answers `GET /api/readiness`: Reads data for the screen at this address.
- **`renewals.py`**: Renewal tracking for certificates, licences and credentials.
  - `RenewalUpdateBody` (class): A data shape used in this file.
  - `list_renewals()` answers `GET /api/renewals`: Reads data for the screen at this address.
  - `update_renewal()` answers `PUT /api/renewals/{asset_id:path}`: Replaces data for the screen at this address.
- **`reports.py`**: Scheduled reports: schedules, recipients and previews.
  - `ScheduleItem` (class): One report schedule: kind, day, hour, minute and time zone.
  - `SchedulesUpdate` (class): The full list of schedules saved from the Scheduled reports screen.
  - `effective_report_schedules()` (function): Return saved report schedules when present, otherwise fall back to Settings.report_schedules.
  - `list_reports()` answers `GET /api/reports`: Reads data for the screen at this address.
  - `save_schedules()` answers `PUT /api/reports/schedules`: Replaces data for the screen at this address.
  - `preview_report()` answers `GET /api/reports/preview`: Reads data for the screen at this address.
- **`risks.py`**: ``GET /api/risks``: what may break next (see sentinel/correlate/risks.py).
  - `get_risks()` answers `GET /api/risks`: Reads data for the screen at this address.
- **`scorecard.py`**: Product Scorecard API (GET /api/scorecard).
  - `get_scorecard()` answers `GET /api/scorecard`: Per-product scorecard: healthy components %, p95 latency + same-source delta, change points, CVEs, dominant layer.
- **`search.py`**: Find asset: one search box in the header for apps, components, servers, IPs, VIPs and tickets.
  - `search_inventory()` (function): Inventory matches for ``q`` (already lower-case and stripped).
  - `find_asset()` answers `GET /api/search`: Reads data for the screen at this address.
- **`security.py`**: Security CVE & EOL API (GET /api/security).
  - `get_security_overview()` answers `GET /api/security`: Reads data for the screen at this address.
- **`settings.py`**: Settings saved from the UI (AI, ServiceNow, Jenkins) and the preflight check.
  - `get_settings()` answers `GET /api/settings`: Reads data for the screen at this address.
  - `update_settings()` answers `PUT /api/settings`: Replaces data for the screen at this address.
  - `preflight()` answers `POST /api/settings/preflight`: Creates or runs data for the screen at this address.
- **`shared_infra.py`**: ``GET /api/shared-infra``: shared infra other teams own, and the incidents it caused us.
  - `servicenow_client()` (function): The app's ServiceNow client, or one built from settings (closed afterwards); None when ServiceNow is not configured or still holds the example URL.
  - `shared_infra_report()` (function): The report behind the endpoint (also used by the Leadership summary).
  - `get_shared_infra()` answers `GET /api/shared-infra`: Reads data for the screen at this address.
- **`slos.py`**: SLO screen: availability against the objective and how much error budget is left.
  - `list_slos()` answers `GET /api/slos`: Reads data for the screen at this address.
- **`status_page.py`**: The simple status page: up or down for every app.
  - `get_status_page()` answers `GET /api/status`: Reads data for the screen at this address.
- **`subscriptions.py`**: Follow apps and get a daily digest: GET/PUT /api/subscriptions (the signed-in person's own).
  - `SubscriptionBody` (class): A data shape used in this file.
  - `my_subscription()` answers `GET /api/subscriptions`: Reads data for the screen at this address.
  - `update_subscription()` answers `PUT /api/subscriptions`: Replaces data for the screen at this address.
- **`switches.py`**: API endpoints for inspecting and toggling SENTINEL switches.
  - `SwitchUpdate` (class): Turning a switch on or off, or pausing it until a time.
  - `get_switches_tree()` answers `GET /api/switches`: Reads data for the screen at this address.
  - `set_switch()` answers `PUT /api/switches/{kind}/{key:path}`: Replaces data for the screen at this address.
  - `get_ui_config()` (function): Build UI phase & switched-off view metadata for /api/bootstrap.
- **`topology.py`**: The dependency map used by the Impact screen.
  - `request_states()` (function): Component states for a web request, with switched-off components shown as disabled at once.
  - `get_topology()` answers `GET /api/topology`: Reads data for the screen at this address.
- **`traces.py`**: Services and traces (phase 2, off until an app sets ``tracing.enabled``).
  - `list_services()` answers `GET /api/services`: Reads data for the screen at this address.
  - `get_service()` answers `GET /api/services/{name}`: Reads data for the screen at this address.
  - `list_traces()` answers `GET /api/services`: Reads data for the screen at this address.
  - `get_trace()` answers `GET /api/services/{trace_id}`: Reads data for the screen at this address.
- **`versions.py`**: Versions and drift: what runs where, and what differs from its group or target.
  - `get_versions()` answers `GET /api/versions`: Reads data for the screen at this address.
- **`view_gate.py`**: Switching a view off on the Features page also closes the APIs behind it.
  - `views_for_path()` (function): Finds which views use the API at this address.
  - `view_gate()` (function): App-wide dependency: 403 when every view that uses this API is switched off.
- **`what_changed.py`**: GET /api/apps/{app}/what-changed: everything that changed for one app (Map side panel, app page).
  - `get_what_changed()` answers `GET /api/apps/{app_id}/what-changed`: Reads data for the screen at this address.

#### `backend/sentinel/approvals/`

The approval rules: who must approve what (operator, then manager), and emergency override.

- **`__init__.py`**: Marks this folder as a Python package.
- **`policy.py`**: Which roles must approve which kind of request.
  - `is_business_hours()` (function): Return True if local time in owner_region is Mon-Fri 08:00-19:00 (or configured).
  - `required_approvals()` (function): Determine required approval roles for an incident or fix_action request.
- **`requests.py`**: Approving, rejecting and emergency override for requests.
  - `NotAllowed` (class): Raised when an approval action violates policy.
  - `Approval` (class): One person's approval: who, which role, when.
  - `Request` (class): A request waiting for approval (an incident or a fix action).
  - `RequestRow` (class): PostgreSQL storage for approval requests.
  - `request_from_row()` (function): The stored request as the dataclass the approval rules work on.
  - `approve()` (function): Adds an approval and moves the request on when all needed roles have approved.
  - `reject()` (function): Rejects a request.
  - `emergency_override()` (function): Lets an operator go ahead without the manager in an emergency, and tells management.

#### `backend/sentinel/auth/`

Sign-in. Checks the user's password against AD/LDAP, maps AD groups to roles, and signs the session cookie.

- **`__init__.py`**: Marks this folder as a Python package.
- **`ldap.py`**: Checks user names and passwords against Active Directory over LDAPS (and the fake directory for staging tests).
  - `BadCredentials` (class): Raised when username or password is incorrect.
  - `DirectoryUnavailable` (class): Raised when the AD/LDAP directory cannot be reached.
  - `DirectoryUser` (class): User record returned by directory authentication.
  - `Directory` (class): Authentication directory protocol.
  - `LdapDirectory` (class): Active Directory / LDAP authentication over LDAPS.
  - `StagingFakeDirectory` (class): Local staging-only fake directory with default admin ('admin', 'dev') and user ('user') roles.
  - `hash_password()` (function): Hash a password with scrypt (`scrypt$N$r$p$salt_hex$hash_hex`).
  - `verify_password()` (function): Constant-time verification of a `scrypt$...` password hash.
  - `LocalDirectory` (class): Local YAML-backed user directory with scrypt password hashes (for intranet use before SSO/LDAP).
- **`roles.py`**: Roles (viewer, operator, manager, admin), the role check on each endpoint, and the CSRF check on every change.
  - `Role` (class): Access roles ordered from lowest to highest privilege.
  - `SessionUser` (class): Authenticated user extracted from the signed session cookie.
  - `role_for_groups()` (function): Return the highest mapped Role for the user's AD groups, or None.
  - `resolve_user_role()` (function): Resolve role from AD groups plus configured admin_users / viewer_users lists.
  - `get_current_user()` (function): Extract and verify the signed session cookie, re-checking AD groups hourly.
  - `require_role()` (function): FastAPI dependency enforcing minimum role and CSRF on non-GET requests.
- **`session.py`**: Signs and reads the session cookie.
  - `sign_session()` (function): Sign a session payload using itsdangerous.
  - `verify_session()` (function): Verify and decode a signed session token, or return None if invalid/expired.
  - `new_csrf_token()` (function): Generate a random CSRF token.
- **`sso.py`**: Single sign-on with OpenID Connect: authorization code flow with PKCE.
  - `SsoError` (class): Sign-in through the identity provider failed; the message is shown on the login page.
  - `SsoUser` (class): A data shape used in this file.
  - `SsoStart` (class): A data shape used in this file.
  - `group_name()` (function): An AD group as SENTINEL maps it: 'CN=sentinel-admins,OU=..' -> 'sentinel-admins'.
  - `username_from()` (function): 'jdoe@corp.local' or 'CORP\jdoe' -> 'jdoe' (the AD account name).
  - `OidcClient` (class): A data shape used in this file.
  - `sso_config_problem()` (function): Why SSO cannot start, or None.

#### `backend/sentinel/collect/`

Collection. Builds the configuration for the OpenTelemetry gateway and agents, runs the built-in pollers (URL, Avi, NAS, directory), runs custom checks and writes metrics.

- **`__init__.py`**: Marks this folder as a Python package.
- **`agent_config.py`**: Builds the configuration file for the agent on each host.
  - `UnknownHost` (class): Raised when no inventory component or node group lists the requested host.
  - `render_probe_config()` (function): Render probe.json for a host if its component or node group configures probe.
  - `render_agent_config()` (function): Render an OpenTelemetry Collector agent config for a given host.
  - `host_runs_tracing()` (function): True when the app has tracing on and this host's component runs the Java agent.
- **`checks.py`**: Runs the custom Python checks and reads their JSON results.
  - `CheckResult` (class): Result of executing a custom Python health check.
  - `run_check()` (function): Execute a custom check script in a subprocess with timeout and JSON parsing.
- **`gateway_apply.py`**: Keep this VM's gateway config in step with the inventory and the admin switches.
  - `ApplyResult` (class): Whether a new gateway configuration was applied, and any error.
  - `apply_gateway_config()` (function): Writes the new gateway configuration, checks it, and restarts the gateway only if the check passes.
- **`gateway_config.py`**: Builds the OpenTelemetry gateway configuration from the inventory and the switches.
  - `database_endpoint()` (function): Host and port the gateway's receiver for one database connects to (also used by `sentinel ports`).
  - `render_gateway_config()` (function): Render the OpenTelemetry Collector gateway configuration.
  - `tracing_apps()` (function): Apps with ``tracing.enabled`` (and the traces collector switch on): their service names, sample rate and slow threshold.
- **`gateway_env.py`**: Secrets the gateway and VictoriaMetrics need, handed to the child process only.
  - `db_secret_name()` (function): Name of the secret that holds a database password for the gateway.
  - `db_env_key()` (function): Name of the environment variable the gateway reads that password from.
  - `gateway_secret_map()` (function): Environment variable name -> secret name, for every ${env:...} in gateway.yaml.
  - `resolve_env()` (function): Fetch each secret.
- **`k8s_values.py`**: Builds the Helm values for the collector in each Kubernetes cluster.
  - `render_k8s_values()` (function): Render Helm values for the OpenTelemetry daemonset and cluster-collector charts.
- **`labels.py`**: Shared telemetry identity labels, cardinality guard, and canonical health states.
  - `normalize_health_state()` (function): Normalize legacy status aliases (`warning` -> `degraded`, `no_data` -> `unknown`).
  - `health_severity_key()` (function): Sort key ordering worst health states first.
  - `filter_labels()` (function): Drop high-cardinality denied labels and values containing URL query strings.
- **`redaction.py`**: Shared log redaction rules (feeds both gateway OTTL and AI redactor).
  - `RedactionRule` (class): One rule for hiding secrets in logs (a pattern and its replacement).
  - `load_redaction_rules()` (function): Reads the redaction rules from `config/redaction.yaml`.
  - `redact_text()` (function): Applies the redaction rules to a piece of text.
  - `check_re2_compatible()` (function): Raise ValueError if the pattern would be rejected by the collector's Go RE2 engine.
  - `ottl_redaction_statements()` (function): OTTL statements that mask every rule in the body and in string attributes.
- **`snmp.py`**: A small SNMP v2c client (GETBULK walk) for NAS capacity, with no extra dependency.
  - `SnmpError` (class): The agent did not answer, refused the community, or sent something unreadable.
  - `encode_oid()` (function): A helper used by the rest of this area.
  - `bulk_request()` (function): A helper used by the rest of this area.
  - `parse_response()` (function): Varbinds of a GetResponse: (oid, value tag, value).
  - `SnmpV2c` (class): Walks one subtree of an SNMP v2c agent over UDP.
- **`tls_cert.py`**: Shared TLS handshake certificate expiry reader (stdlib ``ssl`` only).
  - `read_tls_cert_expiry()` (function): Perform a TLS handshake to ``host:port`` and return ``(not_after, days_left)``.
  - `read_tls_cert_info()` (function): TLS handshake to ``host:port``; the served certificate's dates, CN, serial and SHA-1/256.
- **`tracing_agent.py`**: Settings for the OpenTelemetry Java agent on the servers of an app with ``tracing.enabled``.
  - `tracing_hosts()` (function): (host, component id) for every server that should run the Java agent.
  - `render_tracing_env()` (function): A helper used by the rest of this area.
  - `render_all_java_on_host()` (function): Host-wide JAVA_TOOL_OPTIONS helper; only allowed for internal apps (refuses vendor apps).
- **`writer.py`**: Turns poll results into metric samples and writes them to VictoriaMetrics.
  - `reason_class()` (function): Map a free-text failure reason to a short, bounded label value.
  - `format_prometheus_text()` (function): Format samples into Prometheus text exposition format.
  - `MetricWriter` (class): Writes samples to every VictoriaMetrics node, never raising on node failure.

#### `backend/sentinel/collect/pollers/`

Small programs that ask one kind of system for its health: a URL, the Avi controller, a NAS filer, LDAP or SSO.

- **`__init__.py`**: Marks this folder as a Python package.
- **`avi.py`**: Asks the Avi controller for virtual service and pool health.
  - `AviController` (class): Client for VMware Avi Load Balancer REST API.
  - `vs_name()` (function): Name of a virtual service: under ``config`` in /api/virtualservice-inventory.
  - `vs_uuid()` (function): A helper used by the rest of this area.
  - `vs_pool_uuids()` (function): Pool uuids of a virtual service: inventory ``pools`` (uuids, refs or objects), else ``config.pool_ref``.
  - `cert_days_left()` (function): Days until an Avi certificate's not_after ("2027-03-01 12:00:00", ISO, or "Mar 1 12:00:00 2027 GMT").
  - `vs_addresses()` (function): VIP addresses of a virtual service: ``vip[].ip_address.addr`` and ``floating_ip.addr``.
  - `discover_pool_members()` (function): Pool members of each virtual service the component names: {vs name: [member, ...]}.
  - `poll_avi()` (function): Poll Avi virtual services matching the component.
  - `capture_avi()` (function): Save one answer of every Avi call the poller makes (private keys removed), to check field names.
- **`breaker.py`**: A circuit breaker: stops calling a system that keeps failing, then tries again later.
  - `retry_delay_with_jitter()` (function): Exponential backoff capped at ``max_s`` with symmetric random jitter.
  - `BreakerOpen` (class): Raised when a circuit breaker is open.
  - `CircuitBreaker` (class): Per-target circuit breaker.
- **`directory.py`**: LDAP and SSO shared-layer pollers.
  - `check_ldap()` (function): Checks an LDAP server answers and a test bind works.
  - `check_sso()` (function): Checks the SSO sign-in page answers.
  - `check_oidc_token()` (function): Time a client-credentials token request.
  - `directory_alert_rules()` (function): Alert rules for the shared LDAP and SSO items that are in the inventory.
- **`k8s_volumes.py`**: Discover which NAS exports each Kubernetes namespace mounts (NFS persistent volumes).
  - `NfsVolume` (class): A data shape used in this file.
  - `nfs_volumes()` (function): A helper used by the rest of this area.
  - `match_export()` (function): Longest export path that is ``path`` or a parent of it.
  - `volume_links()` (function): A helper used by the rest of this area.
  - `list_persistent_volumes()` (function): A helper used by the rest of this area.
- **`nas.py`**: Asks the NAS filer for share health and space used.
  - `NasClient` (class): Protocol for querying NAS capacity and performance.
  - `hr_storage_capacity()` (function): capacity_bytes and used_bytes from a walk of hrStorageEntry.
  - `SnmpNasClient` (class): NAS capacity over SNMP v2c (HOST-RESOURCES-MIB hrStorageTable).
  - `RestNasClient` (class): REST NAS client for vendor JSON capacity/latency endpoints.
  - `poll_nas()` (function): Poll NAS metrics for a component.
- **`registry.py`**: The list of built-in pollers.
  - `BreakerRegistry` (class): Shared registry of per-(kind, target) circuit breakers.
  - `BudgetRegistry` (class): Per-key concurrency limits using ``threading.BoundedSemaphore``.
- **`s3.py`**: Read-only S3 binary-store health check using Python stdlib AWS SigV4 signing.
  - `derive_signing_key()` (function): AWS SigV4 signing key derivation.
  - `sign_sigv4()` (function): Return HTTP headers signed with AWS Signature Version 4 for an empty-body request.
  - `poll_s3_bucket()` (function): Check S3 bucket reachability (`HeadBucket`) and list permission (`ListObjectsV2`).
- **`url.py`**: Checks each URL: does it answer, how fast, and is its certificate valid.
  - `TransportProbe` (class): Measures DNS, TCP, TLS timings and TLS certificate days left.
  - `RealTransportProbe` (class): Real socket/SSL transport probe.
  - `check_url()` (function): Check URL availability, latency timings, status code, and TLS cert days left.

#### `backend/sentinel/collect/templates/db-queries/`

- **`oracle.yaml`**: Settings used by this folder.
- **`postgresql.yaml`**: Settings used by this folder.
- **`sqlserver.yaml`**: Settings used by this folder.

#### `backend/sentinel/connectors/`

Optional links to tools owned by other teams (for now Dynatrace problems).

- **`dynatrace.py`**: Optional: reads open problems from Dynatrace.
  - `ExternalProblem` (class): A problem reported by Dynatrace.
  - `DynatraceConnector` (class): Optional Dynatrace problem feed; makes zero calls when disabled.
- **`dynatrace_sync.py`**: Keeps the open Dynatrace problems (optional feed) in the settings table for the Alerts view.
  - `apps_for()` (function): A helper used by the rest of this area.
  - `load()` (function): A helper used by the rest of this area.
  - `sync_dynatrace()` (function): Read the open problems once; returns the stored status (ok, error, count).
- **`k8s.py`**: Kubernetes node/pod group member discovery.
  - `k8s_group_members()` (function): Discover ready nodes or pods for a NodeGroup with discovery='k8s'.

#### `backend/sentinel/correlate/`

Groups many alerts into one problem with a likely root cause, writes the incident draft and takes the snapshot image.

- **`__init__.py`**: Marks this folder as a Python package.
- **`drafts.py`**: Writes the text of the two linked incidents for a problem.
  - `draft_incidents()` (function): Create paired internal and owner incident drafts for a Problem.
  - `send_approved_incident_request()` (function): Send an approved incident request to ServiceNow; stays 'approved' if ServiceNow is down.
- **`engine.py`**: Groups open alerts into problems by following the dependency graph to the most likely root.
  - `Candidate` (class): An open alert that may belong to a problem.
  - `Problem` (class): A group of alerts with one likely root cause and a confidence score.
  - `ProblemRow` (class): PostgreSQL storage for correlated problems.
  - `change_relation()` (function): How a change relates to an outage that started at ``at``.
  - `correlate()` (function): Group related alerts that start close together into Problems with ranked root candidates.
- **`missed.py`**: Incidents SENTINEL missed: ServiceNow incidents on a monitored CI with no problem near them.
  - `MissedDetectionRow` (class): A data shape used in this file.
  - `ci_owners()` (function): ServiceNow CI → (app or None for a shared item, component id; the app id for an app's own CI).
  - `find_missed()` (function): Incidents with no SENTINEL problem on the same app (or shared item) within 30 minutes.
  - `record_missed()` (function): A helper used by the rest of this area.
- **`risks.py`**: What may break next: items that will hurt one or more apps soon, before any alert fires.
  - `runway_risks()` (function): A helper used by the rest of this area.
  - `expiry_risks()` (function): A helper used by the rest of this area.
  - `ci_nodes()` (function): ServiceNow CI (lower case) → map node, for components, shared items, servers and VIPs.
  - `change_risks()` (function): ServiceNow changes starting soon on an item that apps depend on.
  - `single_point_risks()` (function): A helper used by the rest of this area.
  - `order_risks()` (function): A helper used by the rest of this area.
- **`rootcause.py`**: Root-cause ranking from anomaly timing along the dependency map (Step 4 / A7).
  - `RankedCause` (class): A data shape used in this file.
  - `rank()` (function): Walk down from ``start_node`` (depth 4) and rank nodes with anomalies by earliness, score, signals, and changes.
  - `build_diagnosis_evidence()` (function): Build structured diagnosis evidence for a ranked root-cause candidate.
- **`settings.py`**: Correlation tuning read from ``correlation.yaml`` next to the inventory.
  - `CorrelationWeights` (class): Points added to a root-cause candidate for each piece of evidence.
  - `ConfidenceSettings` (class): confidence = base + per_reason x (number of reasons), capped at max.
  - `CorrelationSettings` (class): Top-level schema of correlation.yaml.
  - `load_correlation_file()` (function): Parse and validate correlation.yaml.
- **`snapshot.py`**: Draws the small snapshot image attached to an incident.
  - `render_chart_png()` (function): Render a compact PNG chart snapshot using matplotlib Agg.
  - `incident_chart()` (function): The root component's status over the last hour, as a PNG for the ServiceNow incident.
- **`tuning.py`**: Learn from operator verdicts: how often each kind of evidence pointed at the real root.
  - `reason_weight()` (function): The correlation.yaml weight behind one candidate reason, or None for a shared rule.
  - `WeightStats` (class): A data shape used in this file.
  - `verdict_rows()` (function): Problems with a verdict in the last ``days`` days: only demo-* rows when ``demo``, else none of them.
  - `tuning_report()` (function): Per-weight right/wrong counts, suggested weights and the YAML to paste.
  - `calibration_table()` (function): Share of confirmed verdicts by number of root reasons (3+ grouped), or None when too few.
  - `calibrated_confidence()` (function): Confidence for a problem with ``reasons`` root reasons: the measured share when known.

#### `backend/sentinel/demo/`

Synthetic demo data, shown only when Demo mode is switched on and always labelled as demo data.

- **`__init__.py`**: Marks this folder as a Python package.
- **`catalog.py`**: Deterministic sample-data metric catalog for the stg_demo environment.
  - `build_context()` (function): A helper used by the rest of this area.
  - `generate_all()` (function): A helper used by the rest of this area.
- **`correlation_seed.py`**: stg_demo sample data for correlation, the dependency map and drift (plan section C6b).
  - `host_apps()` (function): First app that lists each host (for agent rows).
  - `apply_agent_states()` (function): Mark the demo agents that drift should report as silent or never reported.
  - `seed_correlation()` (function): Seed the correlation demo data.
  - `purge_correlation()` (function): Delete discovered links that point at demo nodes (their ids are not demo-*).
- **`feed.py`**: Worker job that writes stg_demo metrics into VictoriaMetrics (with 30-day backfill on first run).
  - `demo_feed()` (function): Write one minute of demo series for every item in inventory-demo/.
- **`guard.py`**: Isolation guards keeping stg_demo metrics, logs, rows and actions away from real work.
  - `DemoActionBlocked` (class): Raised when a remediation action or ITSM call targets a demo item.
  - `is_demo_id()` (function): A helper used by the rest of this area.
  - `hide_demo()` (function): Keep only demo-* rows in stg_demo, and drop all demo-* rows in PROD/STG.
  - `EnvGuardedMetrics` (class): Proxy around MetricsClient that enforces sentinel_env isolation on unscoped queries.
- **`issues_seed.py`**: stg_demo rows for the Open issues view and the server OS donut on Versions & drift.
  - `seed_issues()` (function): A helper used by the rest of this area.
  - `seed_host_os()` (function): A helper used by the rest of this area.
  - `purge_issues()` (function): A helper used by the rest of this area.
  - `seed_journeys()` (function): A helper used by the rest of this area.
  - `purge_journeys()` (function): A helper used by the rest of this area.
  - `seed_dynatrace()` (function): Two open problems as the optional Dynatrace feed would store them.
  - `purge_dynatrace()` (function): A helper used by the rest of this area.
- **`logs.py`**: In-process deterministic log generator for the stg_demo environment.
  - `DemoLogStore` (class): Generates deterministic log lines on demand for inventory-demo/ components.
  - `EnvRoutedLogStore` (class): Routes log queries to DemoLogStore in stg_demo and the real LogStore otherwise.
- **`metrics.py`**: In-process deterministic metrics client for the stg_demo environment.
  - `DemoMetricsClient` (class): Simulated VictoriaMetrics-compatible client backed by sentinel.demo.catalog.
- **`seed.py`**: Seed and purge database rows for the stg_demo environment.
  - `purge_demo()` (function): Delete all demo-* rows from the database (and optionally VictoriaMetrics stg_demo series).
  - `seed_demo()` (function): Populate realistic stg_demo rows across every UI table.
- **`traces.py`**: stg_demo traces: a believable service map, operations and traces for the demo apps with tracing on.
  - `DemoTraceStore` (class): A data shape used in this file.
  - `EnvRoutedTraceStore` (class): DemoTraceStore in stg_demo, the real store elsewhere.

#### `backend/sentinel/discover/`

- **`technology.py`**: Technology detection from observed host process executable names.
  - `load_technologies_file()` (function): A helper used by the rest of this area.
  - `detect()` (function): Return sorted technology names matched by ``process_names``.

#### `backend/sentinel/exceldash/`

- **`__init__.py`**: Marks this folder as a Python package.
- **`reader.py`**: Read and validate per-app Excel dashboard workbooks.
  - `Sheet` (class): One sheet of a workbook: its column names and rows.
  - `ChartSpec` (class): One chart defined on the `_charts` sheet: type, sheet, columns, sort and top-N.
  - `Workbook` (class): A whole workbook after reading: its sheets, charts and warnings.
  - `SheetMeta` (class): A data shape used in this file.
  - `WorkbookMeta` (class): A data shape used in this file.
  - `WorkbookError` (class): Raised when an Excel workbook cannot be read or exceeds safety limits.
  - `read_workbook()` (function): Parse an .xlsx workbook into normalized sheets, chart specs, and warnings.
  - `convert_workbook()` (function): Stream an .xlsx or .csv file into a columnar Parquet cache directory.
  - `load_visible_columns()` (function): Read visible/allowed column names from config/excel-visible-columns.txt.
  - `load_external_charts()` (function): Load optional per-app ChartSpec entries from config/excel-charts.yaml.
- **`shape.py`**: Filter, sort, and shape parsed Excel sheet data into chart payloads.
  - `SortChoice` (class): The sort the user picked on the page: column, direction and top-N.
  - `build_chart()` (function): Shape a ChartSpec + Sheet into the JSON payload expected by the UI.
  - `load_chart_rows()` (function): Read filtered, sorted top-N rows for a chart directly from the Parquet cache.
  - `build_chart_from_cache()` (function): Build a chart payload by slicing only top-N sorted rows from Parquet.
- **`store.py`**: Parquet-cached, background-parsed store of per-app Excel dashboard workbooks.
  - `Entry` (class): One app's workbook in the cache, with the file time it was read at.
  - `ExcelDashStore` (class): Scan a directory of `<app>.xlsx` files, caching parsed Parquet slices by `(mtime_ns, size)`.

#### `backend/sentinel/health/`

Works out the status of every component (healthy, warning, critical, no data, maintenance, disabled) and rolls it up to the app.

- **`__init__.py`**: Marks this folder as a Python package.
- **`default_rules.py`**: Default thresholds used to decide warning and critical.
  - `ThresholdRule` (class): Default health rule for a component kind.
- **`evaluator.py`**: Works out each component's status from its latest metrics.
  - `evaluate()` (function): Evaluate component health states using default rules and write sentinel_component_status (plus sentinel_component_down_kind for no data / stale / unreachable).
- **`groups.py`**: Node group health evaluation.
  - `GroupHealth` (class): Health summary for a single node group.
  - `evaluate_group_health()` (function): Compare discovered online count against expected_count.
- **`host_pct.py`**: Host CPU, memory and disk as percent, from the agent's OpenTelemetry host metrics.
  - `host_up_query()` (function): 1 per host that is up: a scraped ``up``, else host metrics seen in the last 5 minutes.
  - `one_host_up_query()` (function): The same for one host (``host`` or ``host_name`` label).
  - `cpu_busy_query()` (function): Busy CPU percent: the utilization gauge first, else idle seconds over all CPU seconds.
  - `derive_host_pct()` (function): Write cpu_used_pct, cpu_10m_pct, mem_used_pct and disk_used_pct; returns the series count.
- **`rollup.py`**: Rolls component statuses up into one status per app.
  - `ComponentState` (class): Current health state of a single component.
  - `AppHealth` (class): Aggregated health summary for an application.
  - `refine_down()` (function): Mark a code-2 ("critical") state as no_data / stale / unreachable (``down_kind`` and a reason) when the evaluator said so in sentinel_component_down_kind.
  - `fetch_down_kinds()` (function): Ask for sentinel_component_down_kind only when some component shows code 2; a failed query keeps the states as they are (shown as critical, never as healthy).
  - `mark_stale()` (function): Return a copy of states where stale components are marked no_data.
  - `app_status()` (function): Compute rolled-up application health from component states.
  - `off_reason()` (function): Explains why a component is switched off: by itself, its group or app, YAML or a pause.
  - `apply_switches()` (function): Mark every component that is switched off (itself, its app, YAML or a pause) as disabled.

#### `backend/sentinel/history/`

Finds past incidents that look like the current one.

- **`__init__.py`**: Marks this folder as a Python package.
- **`similar.py`**: Finds similar past incidents.
  - `HistoryIncident` (class): A past incident used for comparison.
  - `Match` (class): A past incident that looks like the current one, with a similarity score.
  - `similar()` (function): Find top-k similar past incidents with score >= 0.3.

#### `backend/sentinel/inventory/`

Reads and checks the app YAML files and `shared.yaml`, and builds the dependency graph between apps and components.

- **`__init__.py`**: Marks this folder as a Python package.
- **`action_templates.py`**: Action templates & diagnostic-first multi-step runbook expansion (Step 7 / D4 + C1).
  - `load_action_templates()` (function): A helper used by the rest of this area.
  - `expand_template()` (function): Expand an action template and validate all parameters against allowed patterns.
  - `resolve_fix_action()` (function): Return the action ready to run: a template-based action gets its type, target and risk.
- **`anomaly_config.py`**: Pydantic model and loader for optional ``inventory/anomaly.yaml``.
  - `SpikeSettings` (class): A data shape used in this file.
  - `ColdStartSettings` (class): A data shape used in this file.
  - `CreepSettings` (class): A data shape used in this file.
  - `SilenceSettings` (class): A data shape used in this file.
  - `AgreementSettings` (class): A data shape used in this file.
  - `AnomalyFamilies` (class): A data shape used in this file.
  - `AnomalyOverride` (class): A data shape used in this file.
  - `AnomalyConfig` (class): A data shape used in this file.
  - `load_anomaly_file()` (function): A helper used by the rest of this area.
- **`appmap.py`**: Per-application subgraph and estate-wide dependency graph builders.
  - `build_app_map()` (function): Build a layered, host-capped subgraph for `app_id` plus 1-hop shared/app neighbours.
  - `app_regions()` (function): Regions an app runs in: its ``regions`` list plus the regions of its components and node groups.
  - `build_estate_graph()` (function): Build compact estate-wide graph of apps, shared items, and counted links (no hosts).
- **`connections.py`**: Turn a host's established TCP connections (sent by sentinel-probe) into dependency links.
  - `ConnRow` (class): A data shape used in this file.
  - `parse_rows()` (function): Validate the probe's rows; drop anything malformed.
  - `vip_index()` (function): Avi VIP address -> avi:<vs> node, from discovered ``has_address`` links.
  - `connection_links()` (function): (link, detail) for each row; detail keeps the port and connection count.
  - `record_connections()` (function): A helper used by the rest of this area.
- **`depmap.py`**: The dependency map: apps, components, servers, Avi virtual services, NAS exports and shared items.
  - `Link` (class): One edge of the dependency map.
  - `Node` (class): A data shape used in this file.
  - `host_node()` (function): A helper used by the rest of this area.
  - `avi_node()` (function): A helper used by the rest of this area.
  - `k8s_node()` (function): A helper used by the rest of this area.
  - `nas_node()` (function): A helper used by the rest of this area.
  - `DependencyMap` (class): A data shape used in this file.
  - `build_dependency_map()` (function): Build the dependency map from the inventory plus discovered links.
  - `cached_dependency_map()` (function): ``build_dependency_map`` with a small cache.
- **`drift.py`**: Inventory drift: where what SENTINEL sees differs from what the YAML and hosts files say.
  - `DriftFinding` (class): A data shape used in this file.
  - `declared_host_apps()` (function): host node id -> apps whose YAML or hosts file lists the host.
  - `compute_drift()` (function): All drift findings, warnings first.
  - `drift_to_dict()` (function): A helper used by the rest of this area.
- **`graph.py`**: The dependency graph: which components and shared items each app relies on.
  - `DependencyGraph` (class): Directed dependency graph over components and applications.
- **`hostsfile.py`**: Reads each app's Ansible-style hosts file (hosts/<app>.ini): [windows], [linux] and role groups that fill server lists in the app YAML.
  - `HostsFileError` (class): The hosts file has a line SENTINEL cannot read.
  - `HostsFile` (class): The parsed hosts file: its groups, host variables and each host's OS.
  - `expand_range()` (function): Expand one Ansible range such as ``web[01:03]`` (only the first range; nested ranges recurse).
  - `parse_hosts_ini()` (function): Parse an Ansible INI inventory.
  - `apply_hosts_file()` (function): Return a copy of ``app_file`` with hosts from the hosts file added to its components and node groups.
  - `uses_hosts_file()` (function): Ids of components and node groups that name groups with ``hosts_from``.
- **`links.py`**: Links SENTINEL discovers itself (for example Avi pool members), kept in PostgreSQL.
  - `DiscoveredLinkRow` (class): A data shape used in this file.
  - `record_links()` (function): Insert new links and move ``last_seen`` on known ones.
  - `load_links()` (function): Every link seen in the last ``keep_days`` days (the dependency map drops the older ones itself).
- **`loader.py`**: Loads the YAML files, checks them, and keeps the last good version if a file has an error.
  - `validate_re2_pattern()` (function): Validate that a log pattern regex compiles in Python and avoids lookarounds/backrefs rejected by ClickHouse RE2.
  - `FileError` (class): Validation or load error for a single inventory file.
  - `Inventory` (class): Validated collection of apps, components, and shared items keyed by id.
  - `LoadResult` (class): Result of an inventory reload attempt.
  - `InventoryStore` (class): Loads, validates, and retains the last good version of each app file.
- **`models.py`**: The shape of an app YAML file: components, node groups, signals, log patterns, fix actions and targets.
  - `ProbeConfig` (class): Optional host-side sentinel-probe configuration.
  - `Component` (class): A single monitored component belonging to an application.
  - `NodeGroup` (class): A logical pool of hosts/agents/nodes with an expected count.
  - `SignalOverride` (class): Per-app YAML override for a pack key signal.
  - `LogPatternOverride` (class): Per-app YAML override for a pack crucial log pattern.
  - `FixVerify` (class): Recovery check after a fix action ran: ``expr`` is a MetricsQL/PromQL query that returns at least one series, all non-zero, once the service is back (for example ``max(jenkins_controller_up{sentinel_component="jenkins/oc-1"}) == 1``).
  - `FixAction` (class): An allowed remediation action for an application.
  - `TargetVersion` (class): Expected version for a category and optional component role.
  - `LogField` (class): Structured field extraction rule for an application's logs.
  - `LogRule` (class): Collector-side log filtering and sampling configuration.
  - `ApiField` (class): One value read from the app's own REST API (path is relative to the app URL).
  - `LicenceEndpoint` (class): Where in an app's API to read its licence.
  - `MembersEndpoint` (class): Where in an app's API to read the members of a node group.
  - `AppEndpoints` (class): API endpoints set in the app YAML.
  - `JvmConfig` (class): A data shape used in this file.
  - `TracingConfig` (class): Code-level tracing (phase 2, off by default) with the OpenTelemetry Java agent.
  - `JiraIssues` (class): Open Jira issues of this app: a project key, or a JQL that selects open issues.
  - `GithubIssues` (class): Open GitHub issues (pull requests left out) of these repositories.
  - `IssuesConfig` (class): Where the Open issues view reads this app's issues (see docs/guides/inventory.md).
  - `DynatraceConfig` (class): Which Dynatrace problems belong to this app (optional Dynatrace feed).
  - `JourneyStep` (class): One step of a golden journey.
  - `Journey` (class): A synthetic user journey SENTINEL runs on a schedule (Health checks → Journeys).
  - `TeamConfig` (class): Owner-group routing configuration from inventory/teams.yaml.
  - `TeamsFile` (class): A data shape used in this file.
  - `GoldenPath` (class): An ordered chain of apps that delivery depends on (inventory/golden-path.yaml).
  - `GoldenPathFile` (class): A data shape used in this file.
  - `Credential` (class): A credential, certificate, or key tracked for expiry (TLS, CyberArk PVWA, CCP file, or manual).
  - `AppFile` (class): Top-level inventory definition for an application (v1 or v2).
- **`paths.py`**: Auto-derived network connectivity matrix from inventory + manual overrides (`connectivity.yaml`).
  - `NetworkPath` (class): A data shape used in this file.
  - `derive_paths()` (function): Derive ``from -> to (host:port)`` connectivity paths from inventory and apply manual overrides.
  - `load_manual_paths()` (function): Entries of ``<inventory>/connectivity.yaml`` (``paths:`` list); empty when the file is absent.
  - `probe_paths_for_host()` (function): Paths the probe on ``host`` checks: those whose ``src`` is the host's group or component (``app/id``), only on the first PROBE_HOSTS_PER_GROUP hosts of that group.
- **`shared.py`**: The shape of `shared.yaml`: LDAP, SSO, shared Kubernetes clusters, Avi controllers, NAS filers.
  - `SharedItem` (class): Infrastructure item shared across multiple applications.
  - `SharedFile` (class): Top-level shared.yaml schema.
- **`shared_status.py`**: Status of shared infrastructure items (Avi controllers, LDAP/SSO, NAS filers, PostgreSQL, Kubernetes).
  - `SharedState` (class): A data shape used in this file.
  - `dependents()` (function): Component ids (``app/comp``) of enabled apps whose ``depends_on`` names ``shared/<id>``.
  - `shared_states()` (function): ``{"shared/<id>": SharedState}`` for every shared item in ``inv``.
  - `read_shared_checks()` (function): ``(up, not_ready)`` per shared id from the LDAP/SSO check metrics.
- **`watch.py`**: Reload the API's inventory when a YAML or hosts file changes.
  - `InventoryWatcher` (class): Checks the inventory files every ``interval_s`` seconds; started and stopped with the API.

#### `backend/sentinel/issues/`

- **`__init__.py`**: Open issues from Jira and GitHub, per app (the Open issues view).
- **`clients.py`**: Read-only clients for open issues: Jira (Data Center or Cloud) and GitHub (or Enterprise).
  - `IssueSourceError` (class): The issue tracker refused or failed; the message is shown in the view.
  - `Issue` (class): A data shape used in this file.
  - `jira_jql()` (function): A helper used by the rest of this area.
  - `JiraClient` (class): A data shape used in this file.
  - `GithubClient` (class): A data shape used in this file.
- **`models.py`**: Helper code for this area.
  - `IssueRow` (class): One open Jira or GitHub issue of an app, as last read by the sync_issues job.
- **`sync.py`**: sync_issues job: read every app's open Jira and GitHub issues into ``open_issues``.
  - `SyncResult` (class): A data shape used in this file.
  - `wanted()` (function): (app, source) pairs that have YAML config and a configured server.
  - `jira_http()` (function): A helper used by the rest of this area.
  - `github_http()` (function): A helper used by the rest of this area.
  - `fetch()` (function): A helper used by the rest of this area.
  - `store()` (function): A helper used by the rest of this area.
  - `save_status()` (function): A helper used by the rest of this area.
  - `sync_issues()` (function): A helper used by the rest of this area.

#### `backend/sentinel/itsm/`

ServiceNow: reads change requests and creates incidents.

- **`__init__.py`**: Marks this folder as a Python package.
- **`models.py`**: The ServiceNow record shapes SENTINEL uses.
  - `Change` (class): A ServiceNow change request.
  - `Incident` (class): A ServiceNow incident.
  - `priority_label()` (function): ServiceNow priority ("1 - Critical", "1", 1) as "P1".."P5"; "" when unknown.
  - `RequestItem` (class): A ServiceNow request item.
  - `IncidentDraft` (class): An incident SENTINEL has written but not yet sent.
  - `ChangeRow` (class): Synced ServiceNow change requests.
  - `changes_between()` (function): Select the changes that touch the window [since, until].
  - `parse_snow_dt()` (function): Turns a ServiceNow date text into a proper date and time.
- **`servicenow.py`**: The ServiceNow client: read changes, create incidents.
  - `is_sys_id()` (function): True when ``value`` is a 32-character hex ServiceNow sys_id.
  - `ItsmUnavailable` (class): Raised when ServiceNow fails after retries.
  - `ServiceNow` (class): ServiceNow Table API client with paging and exponential backoff retries.

#### `backend/sentinel/jobs/`

The list of background jobs (what runs, how often) and the code for each job.

- **`__init__.py`**: Marks this folder as a Python package.
- **`archive_logs.py`**: Moves old logs from ClickHouse to Parquet files on the NAS.
  - `archive_day()` (function): Export one UTC day of otel_logs to nas_dir/logs/YYYY/MM/DD.parquet.
- **`backup_status.py`**: Checks that last night's backups exist and are recent.
  - `BackupStatus` (class): Status of a nightly backup target.
  - `check_backups()` (function): Read backup-status.json for each target and mark critical if missing, failed, or >26h old.
- **`common.py`**: Helpers shared by the worker job modules.
  - `bounded_map()` (function): ``[fn(i) for i in items]`` with at most ``limit`` running at the same time.
- **`correlate_jobs.py`**: Correlation and ServiceNow jobs: problems, incident requests and change sync.
- **`credential_jobs.py`**: Daily credential and certificate expiry scan (``credential_expiry`` job).
  - `scan_credentials()` (function): Build the expiry samples for every credential in the inventory (no I/O of its own).
  - `credential_expiry()` (function): Worker job: scan every credential once a day (02:30 UTC) and write the series.
- **`db_jobs.py`**: PostgreSQL top-query delta collection from pg_stat_statements (Step 3 / B3).
  - `DbQueryStatRow` (class): Per-bucket delta of a pg_stat_statements query (migration 0025).
  - `QueryDelta` (class): A data shape used in this file.
  - `compute_deltas()` (function): Compute positive deltas since ``prev``; resets (counter decreased) skip one interval.
- **`estate_jobs.py`**: Estate jobs: node groups, agent fleet, host file changes, CVE scan, directory and gateway config.
- **`incidents.py`**: Sends approved incidents to ServiceNow.
  - `send_incident()` (function): Send an approved incident request to ServiceNow; queue with backoff if unavailable.
  - `send_pending_incidents()` (function): Retry approved incident requests waiting on ServiceNow.
- **`issue_jobs.py`**: Worker jobs that read outside lists: open Jira/GitHub issues, the on-call rota and Dynatrace problems.
- **`predict_jobs.py`**: Prediction jobs: baselines, anomalies, creep, change points and log patterns.
- **`registry.py`**: Every background job, with its timer: pollers, alerts, correlation, reports, backups and more.
  - `builtin_alert_rules()` (function): Rules that come from packs, key signals, the built-in "app down" checks and shared LDAP/SSO.
  - `expiry_alert_rules()` (function): Final plan E3: one rule per expiry-ladder step for credentials and certificates from the credentials: blocks (sentinel_credential_days_left, written daily by credential_expiry).
  - `probe_alert_rules()` (function): Rules on what the host probe reports (final plan D1/D3).
  - `default_jobs()` (function): Return the standard worker job list.

#### `backend/sentinel/journeys/`

Synthetic user journeys: scripted steps such as log in, clone a repo, start a Jenkins build, upload and download a file.

- **`__init__.py`**: Marks this folder as a Python package.
- **`runner.py`**: Runs a journey step by step and records the result.
  - `JourneyRun` (class): The result of one run of a journey, step by step.
  - `run_journey()` (function): Execute a synthetic journey (a YAML file or its parsed dict), marking remaining steps skipped on first failure.
- **`schedule.py`**: Runs each app's golden journeys (app YAML ``journeys:``) when due and keeps the last run.
  - `journey_key()` (function): A helper used by the rest of this area.
  - `last_runs()` (function): Last run of each journey (of one app when given), newest first.
  - `screenshot()` (function): A helper used by the rest of this area.
  - `due()` (function): Journeys that are switched on and whose last run is older than their interval.
  - `record()` (function): A helper used by the rest of this area.
  - `run_due()` (function): Run every due journey, store its last run and return the journey_up / duration samples.

#### `backend/sentinel/journeys/steps/`

One file per kind of journey step.

- **`__init__.py`**: Shared types and helpers for synthetic journey steps.
  - `StepResult` (class): The result of one journey step: passed or failed, how long it took, and a screenshot if it failed.
  - `StepContext` (class): What a step needs: URLs, the HTTP client and secrets.
- **`browser.py`**: Playwright browser journey step.
  - `run()` (function): Opens a page in a headless browser and follows scripted clicks.
- **`git.py`**: Git journey step (ls-remote and optional push/reset via GIT_ASKPASS).
  - `run()` (function): Clones a test repository to check Git works end to end.
- **`http.py`**: HTTP journey step.
  - `run()` (function): Runs an HTTP step: calls a URL and checks the answer.
- **`jenkins.py`**: Jenkins build journey step.
  - `run()` (function): Starts a small Jenkins test job and waits for it to finish.
- **`upload_download.py`**: Artifact repository upload/download/SHA-256/delete journey step.
  - `run()` (function): Uploads a test file and downloads it again (for example to Artifactory).

#### `backend/sentinel/logs/`

- **`__init__.py`**: SENTINEL log query language, field extraction, and saved searches.
- **`query.py`**: Hand-written tokenizer, AST parser, ClickHouse SQL compiler, and DemoLogStore evaluator for SENTINEL Query Language (Step 5 / C1).
  - `QueryParseError` (class): A data shape used in this file.
  - `Token` (class): A data shape used in this file.
  - `tokenize()` (function): A helper used by the rest of this area.
  - `TermNode` (class): A data shape used in this file.
  - `BoolNode` (class): A data shape used in this file.
  - `AggSpec` (class): A data shape used in this file.
  - `StatsCmd` (class): A data shape used in this file.
  - `TopRareCmd` (class): A data shape used in this file.
  - `SortCmd` (class): A data shape used in this file.
  - `FieldsCmd` (class): A data shape used in this file.
  - `HeadCmd` (class): A data shape used in this file.
  - `QueryAST` (class): A data shape used in this file.
  - `parse_query()` (function): A helper used by the rest of this area.
  - `compile_clickhouse()` (function): Compile AST to parameterized ClickHouse SQL.
  - `eval_demo()` (function): Execute AST in-memory over DemoLogStore LogLines (stg_demo).
  - `extract_fields_from_line()` (function): Extract configured LogFields from a single raw log line (POST /api/logs/fields/test).
- **`saved.py`**: Saved log searches SQLAlchemy model (migration 0025).
  - `SavedSearchRow` (class): A data shape used in this file.

#### `backend/sentinel/notify/`

- **`chat_send.py`**: Outgoing ChatOps cards for Slack (Block Kit) and Microsoft Teams (Adaptive Cards).
  - `build_alert_card()` (function): Build a Slack Block Kit or Teams Adaptive Card payload for a P1/P2 alert.
  - `build_approval_card()` (function): Build a Slack Block Kit or Teams Adaptive Card payload for a pending approval request.
  - `post_chat_card()` (function): Post a card to the configured ChatOps webhook when chatops_enabled is True.
  - `post_chat_card_async()` (function): Post a card on a background thread so an API call or worker tick never waits on Slack/Teams.
  - `update_chat_card()` (function): Update an existing Slack/Teams card via its response_url after an action completes.
- **`chatops.py`**: Signed bidirectional ChatOps action handler (Slack / Teams interactive callbacks).
  - `verify_chatops_signature()` (function): Verify Slack v0 HMAC signature with a 5-minute replay window.
  - `verify_teams_signature()` (function): Verify Microsoft Teams outgoing-webhook HMAC-SHA256 Authorization header.
  - `resolve_chat_user()` (function): Map a Slack/Teams user identity to a SENTINEL SessionUser via AD groups.
  - `handle_chatops_action()` (function): Acknowledge an alert from chat.
  - `parse_callback()` (function): Normalise the three body shapes SENTINEL accepts into user, action, target_id, reason, response_url.

#### `backend/sentinel/oncall/`

The on-call rota and the Excel template people fill in.

- **`__init__.py`**: Marks this folder as a Python package.
- **`rota.py`**: Reads the on-call rota.
  - `RotaError` (class): Raised when an on-call rota file has invalid rows.
  - `OncallShiftRow` (class): One day of the uploaded on-call rota for one region.
  - `Shift` (class): One on-call shift: date, region and who is primary, secondary and manager.
  - `import_rota()` (function): Parse an on-call rota from XLSX or CSV with columns Date|Region|Primary|Secondary|Manager.
  - `on_call()` (function): Return the active shift for the given UTC instant in the region's local timezone.
  - `save_rota()` (function): Store uploaded shifts.
  - `current_shift()` (function): The stored shift that covers ``now`` in ``region`` (an IANA time zone such as Asia/Kolkata).
- **`sync.py`**: Read the on-call rota workbook from the wiki (the same file people would upload).
  - `RotaSyncError` (class): A data shape used in this file.
  - `rota_format()` (function): A helper used by the rest of this area.
  - `fetch_rota()` (function): A helper used by the rest of this area.
  - `sync_rota()` (function): Fetch, parse and store the rota; returns and saves the run's status.
  - `last_sync()` (function): A helper used by the rest of this area.

#### `backend/sentinel/packs/`

One folder per vendor product (Jenkins, Bitbucket, Artifactory and so on). A pack knows how to call that product's API, which numbers matter (signals) and which built-in alert rules to use.

- **`base.py`**: The pack framework: how a pack is registered, how its rules are loaded, and the built-in 'API down' and 'URL down' rules every app gets.
  - `Target` (class): One pollable HTTP target resolved from a ``kind: url`` component.
  - `PackCheck` (class): Result of a pack healthcheck.
  - `LicenceInfo` (class): Licence expiry and seat usage.
  - `Member` (class): A discovered member of a node group.
  - `KeySignal` (class): A key performance signal for an application.
  - `LogPattern` (class): A crucial log pattern to watch for an application.
  - `AppPack` (class): Protocol for tool-specific monitoring packs.
  - `register_pack()` (function): Adds a pack to the list of known packs.
  - `pack_for()` (function): Finds the pack for an app's product.
  - `load_rules_yaml()` (function): Load AlertRule list from a pack's rules.yaml file.
  - `load_log_patterns_yaml()` (function): Load LogPattern list from a pack's logpatterns.yaml file.
  - `apply_signal_overrides()` (function): Apply per-app YAML signal overrides (enabled, warn, crit, title, pinned).
  - `apply_log_pattern_overrides()` (function): Apply per-app YAML log pattern overrides (enabled, severity, min_count_5m).
  - `signal_alert_rules()` (function): Convert KeySignal warn/crit thresholds into AlertRule objects.
  - `app_down_rules()` (function): The "app is down" rules every enabled app gets, whatever its pack.
  - `resolve_targets()` (function): Resolve enabled, non-placeholder ``kind: url`` hosts into ``Target`` objects.
  - `resolve_url_and_auth()` (function): Return (base_url, headers, basic_auth) from the app's first url component.
  - `safe_poll()` (function): Execute pack poll with breaker and standardized error samples.
  - `http_check()` (function): Shared pack health check: GET <app URL><path> with the app's auth.
- **`capture.py`**: Records real API answers so pack tests can replay them.
  - `capture_fixtures()` (function): Capture and redact JSON responses from product endpoints into out_dir.
- **`endpoints.py`**: Generic ways to read a version, a licence or a member list from an app's API.
  - `EndpointError` (class): The configured path or field did not match the API response.
  - `dig()` (function): Follow a dotted path ("a.b.0.c") through dicts and lists.
  - `endpoint_version()` (function): Reads a version number from a configured API address.
  - `endpoint_licence()` (function): Reads licence details from a configured API address.
  - `endpoint_members()` (function): Reads a member list from a configured API address.
  - `app_version()` (function): Gets an app's version, from its pack or from a configured address.
  - `app_licence()` (function): Gets an app's licence, from its pack or from a configured address.
  - `app_counts()` (function): Size counts from the app's API, such as repositories or projects ({} when the pack has none).
  - `group_members()` (function): Gets the members of a node group.
- **`facts.py`**: Stores facts that packs learn, such as version and licence expiry.
  - `PackFactRow` (class): Latest version and licence facts collected from product APIs.

#### `backend/sentinel/packs/aquasec/`

The **aquasec** pack.

- **`__init__.py`**: Registers the pack.
- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `AquaSecPack` (class): Aqua Security Enterprise app pack.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/argocd/`

The **argocd** pack.

- **`__init__.py`**: Registers the pack.
- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `ArgoCdPack` (class): Argo CD app pack.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/argoworkflows/`

The **argoworkflows** pack.

- **`__init__.py`**: Registers the pack.
- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `ArgoWorkflowsPack` (class): Argo Workflows app pack.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/artifactory/`

The **artifactory** pack.

- **`geo.py`**: Artifactory replication between sites.
  - `replication_lag()` (function): Extract per-site replication lag and status.
- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `ArtifactoryPack` (class): JFrog Artifactory app pack.
- **`signals.py`**: Metrics produced outside the base HTTP poll fixture (e.g.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/bitbucket/`

The **bitbucket** pack.

- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `BitbucketPack` (class): Atlassian Bitbucket Data Center app pack.
- **`signals.py`**: Mirror metrics emitted when mirror endpoints are configured.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/fortify/`

The **fortify** pack.

- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `FortifyPack` (class): Fortify Software Security Center app pack.
- **`signals.py`**: Sensor metrics emitted when ScanCentral sensors are registered.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/generic/`

The **generic** pack.

- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `GenericPack` (class): Default pack for any app without a dedicated integration.
- **`signals.py`**: The key numbers (signals) for this product and their warning and critical levels.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/github/`

The **github** pack.

- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `GitHubPack` (class): GitHub Enterprise Server app pack.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/internal_service/`

The **internal_service** pack.

- **`__init__.py`**: Registers the pack.
- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `InternalServicePack` (class): Shared pack for internal services (OTKR, MCP server, Code review, Auto-remediation).
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/jenkins/`

The **jenkins** pack.

- **`agent_map.py`**: Join Jenkins controller API agent lists with host `agent.bat` / `agent.sh` configs.
  - `AgentAssignment` (class): A data shape used in this file.
  - `join_agent_map()` (function): Resolve each host's controller/OC assignment across API and script sources.
- **`agents.py`**: Jenkins build agents across every Operations Center and every controller, and the agent map.
  - `configure()` (function): Apply SENTINEL_JENKINS_POLL_WORKERS / _MAX_CONTROLLERS_PER_POLL / _TIER_PATTERNS.
  - `tuning()` (function): A helper used by the rest of this area.
  - `tier_of()` (function): Tier from a controller name: SENTINEL_JENKINS_TIER_PATTERNS maps a word to a tier.
  - `AgentScan` (class): A data shape used in this file.
  - `scan_agents()` (function): Every agent of every OC and controller of this Jenkins app (cached two minutes).
  - `refresh_scan()` (function): Fresh read with this install's pool size and tier words, stored for group_members to reuse.
  - `agent_map_samples()` (function): One ``jenkins_agent_assignment`` series per host (value 1) and per-controller counts.
  - `file_rows_from_metrics()` (function): Probe agent-script results: host, controller URL, agent name (the -secret is never read).
- **`controllers.py`**: Finds the controllers a CloudBees Operations Center manages, with their names and online status, from its API.
  - `Controller` (class): One controller found from the Operations Center: name, status and its own URL.
  - `discover_controllers()` (function): Controllers under the Operations Center at ``base``; [] for a plain Jenkins.
- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `JenkinsPack` (class): CloudBees Jenkins app pack.
- **`signals.py`**: The key numbers (signals) for this product and their warning and critical levels.
- **`tab.py`**: Data for the Jenkins 'Ops' tab on the app page (queue, executors, agents).
  - `fetch_jenkins_ops()` (function): Calls the Jenkins API with the API token and returns the Ops tab data.
  - `agent_map()` (function): Agent host -> controller/OC from the node-group job (series jenkins_agent_assignment).
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/nexusiq/`

The **nexusiq** pack.

- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `NexusIqPack` (class): Sonatype Nexus IQ app pack.
- **`signals.py`**: Metrics the Nexus IQ rules read that other collectors write.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/performancecenter/`

The **performancecenter** pack.

- **`__init__.py`**: Registers the pack.
- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `PerformanceCenterPack` (class): OpenText / Micro Focus LoadRunner Enterprise (Performance Center) pack.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/sonarqube/`

The **sonarqube** pack.

- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `SonarQubePack` (class): SonarQube app pack.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/teamcity/`

The **teamcity** pack.

- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `TeamCityPack` (class): JetBrains TeamCity app pack.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/predict/`

Early warning: normal ranges (baselines), anomaly and change-point detection, and new log patterns.

- **`__init__.py`**: Marks this folder as a Python package.
- **`baseline.py`**: Learns normal ranges and finds sudden level shifts (change points).
  - `NotEnoughHistory` (class): Raised when fewer than 14 days of history are available.
  - `Baseline` (class): Hour-of-week median and MAD baseline (168 buckets).
  - `fit_baseline()` (function): Learns the normal range of a metric for each hour of the week.
  - `score()` (function): Compute robust z-score against the hour-of-week baseline.
  - `change_points()` (function): Detect step shifts using two-sided CUSUM over normalized series.
- **`detectors.py`**: Pure anomaly detectors for spikes, cold starts, slow creeps, shifts, silence, and signal agreement.
  - `Finding` (class): A data shape used in this file.
  - `spike()` (function): A helper used by the rest of this area.
  - `cold_start()` (function): A helper used by the rest of this area.
  - `creep()` (function): A helper used by the rest of this area.
  - `shift()` (function): A helper used by the rest of this area.
  - `silence()` (function): A helper used by the rest of this area.
  - `agreement()` (function): Count distinct signals with findings within ``minutes`` of each entity's latest finding.
- **`log_patterns.py`**: Groups log lines into patterns and spots new or growing ones.
  - `PatternFinding` (class): A new or suddenly frequent log pattern.
  - `PatternMiner` (class): Mines log templates per app using Drain3 and flags new or surging patterns.
- **`model_state.py`**: Saved state of the anomaly baselines and the Drain3 log template miners (tables from migration 0027).
  - `BaselineModelRow` (class): Metadata for a fitted anomaly-detection baseline model.
  - `LogTemplateStateRow` (class): Serialized Drain3 TemplateMiner state per application.
- **`signals.py`**: Unified signal catalogue for anomaly detection (Plan 17 Step 1 / A1).
  - `SignalSpec` (class): A data shape used in this file.
  - `catalogue()` (function): Build the active anomaly signal catalogue for all enabled apps in ``inv``.
- **`store.py`**: PostgreSQL storage for prediction results (baselines, log patterns, and anomalies).
  - `BaselineRow` (class): Hour-of-week baseline for one app/signal/entity (tables 0006 + 0024).
  - `LogPatternRow` (class): Mined log template per app/component (migrations 0007, 0011, 0024).
  - `AnomalyRow` (class): Detected anomaly across slowness, resource, logs, or errors (migration 0024).
  - `baseline_id()` (function): Makes the id under which a baseline is saved.
  - `pattern_id()` (function): Makes the id under which a log pattern is saved.
  - `anomaly_id()` (function): A helper used by the rest of this area.

#### `backend/sentinel/reports/`

Weekly and monthly reports: when they are due and how they are drawn.

- **`__init__.py`**: Marks this folder as a Python package.
- **`render.py`**: Decides when a report is due and builds its HTML and PDF.
  - `is_schedule_due()` (function): Return True if now_utc matches the schedule's day/hour/minute in its timezone.
  - `render_report()` (function): Render an SLA report to PDF, gracefully showing 'Data unavailable' if a store is down.

#### `backend/sentinel/secrets/`

Fetches passwords and keys at run time from CyberArk CCP, Conjur, or (only in staging and tests) environment variables.

- **`__init__.py`**: `get_secret(name)`: the one function the rest of the code uses to get a secret.
  - `SecretMissing` (class): Raised when a secret name or object does not exist.
  - `SecretBackendUnavailable` (class): Raised when the secret backend cannot be reached.
  - `SecretRef` (class): Reference to a secret in CyberArk CCP / Conjur.
  - `SecretProvider` (class): Protocol for secret backends.
  - `SecretCache` (class): In-memory 10-minute cache with hourly audit callback.
  - `load_secret_refs()` (function): Reads the list of secret names and where each one is stored.
  - `build_secret_provider()` (function): Build the configured SecretProvider from Settings.
  - `configure_secrets()` (function): Initialize the process-wide secret cache.
  - `reset_secrets()` (function): Clear the configured secret cache (for tests).
  - `get_secret()` (function): Fetch a secret by logical name using the configured provider.
  - `fetch_object()` (function): Fetch one object from a given safe with the SENTINEL AppID, bypassing the cache.
- **`conjur.py`**: Fetches secrets from Conjur (for later).
  - `ConjurProvider` (class): CyberArk Conjur REST secret provider.
- **`cyberark_ccp.py`**: Fetches secrets from CyberArk CCP using a client certificate.
  - `CyberArkCcpProvider` (class): CyberArk Central Credential Provider over mutual TLS.
- **`cyberark_pvwa.py`**: Read-only CyberArk PVWA REST client for credential metadata & expiry tracking.
  - `parse_credential_expiry()` (function): Return (days_left_or_None, rotation_ok) from PVWA account metadata.
  - `CyberArkPvwaClient` (class): Read-only PVWA client using Logon -> GET /Accounts -> Logoff (never retrieves secrets).
- **`env.py`**: Reads secrets from `SENTINEL_SECRET_...` environment variables (staging and tests only).
  - `EnvProvider` (class): Staging-only environment & local-file secret provider (blocked in prod).
- **`x509_dates.py`**: Minimal stdlib ASN.1/DER X.509 certificate validity reader (no ``cryptography`` dependency).
  - `parse_der_certificate_dates()` (function): Return ``(not_before, not_after)`` UTC datetimes from DER-encoded X.509 certificate bytes.
  - `parse_der_certificate_info()` (function): Dates plus serial (hex), subject/issuer common names and raw names of one DER certificate.
  - `leaf_index()` (function): Index of the end-entity certificate in a chain given in any order.
  - `parse_certificates()` (function): Parse PEM text (single or chain) or base64 DER.

#### `backend/sentinel/security/`

CVE findings from SBOM scans and end-of-life checks.

- **`__init__.py`**: Security vulnerability and EOL scanning.
- **`eol.py`**: End-of-life (EOL) version checker against offline versions/eol.yaml.
  - `load_eol_map()` (function): Reads `versions/eol.yaml`.
  - `check_eol()` (function): Checks one product version against the end-of-life dates.
- **`scan.py`**: Offline Trivy SBOM scanning and CVE finding lifecycle.
  - `CveFindingRow` (class): Persisted CVE finding per host & package (closed rather than deleted when fixed).
  - `parse_trivy_results()` (function): Reads the vulnerabilities Trivy found in an SBOM.
  - `scan_sbom_file()` (function): Runs Trivy on one host's SBOM.
  - `trivy_db_age_days()` (function): How old the offline vulnerability database is.
  - `sync_host_findings()` (function): Saves the CVE findings for a host, removing ones that are fixed.

#### `backend/sentinel/stores/`

Clients for the two data stores: VictoriaMetrics (metrics) and ClickHouse (logs).

- **`__init__.py`**: Marks this folder as a Python package.
- **`fanout.py`**: Helper code for this area.
  - `gather()` (function): Run independent store calls at the same time.
- **`logs.py`**: The ClickHouse client: search logs, count matches, facets and volume over time.
  - `text_match()` (function): How a free-text search is matched: ("word", w) for one plain word, matched as a whole word (uses the Body token index); ("substring", t) otherwise.
  - `body_matches()` (function): The same rule as text_match, in Python (demo store).
  - `LogQuery` (class): Parameters for searching otel_logs.
  - `LogLine` (class): A single log record returned from ClickHouse.
  - `observed_at()` (function): When the gateway first saw the line, or None when not recorded.
  - `arrival_delay_s()` (function): Seconds between the line's own time and when it reached SENTINEL (never negative).
  - `is_redacted()` (function): A helper used by the rest of this area.
  - `PatternCount` (class): Aggregated counts and timestamps for one regex pattern.
  - `CountRow` (class): Bucketed total and error counts grouped by resource dimensions.
  - `LogStore` (class): Protocol for searching stored logs.
  - `build_where()` (function): The WHERE clause and parameters shared by search, volume and facets.
  - `build_search_sql()` (function): Build a parameterised ClickHouse SQL query against otel_logs.
  - `ClickHouseLogStore` (class): ClickHouse implementation of LogStore querying otel_logs with node failover.
- **`metrics.py`**: The VictoriaMetrics client: instant and range queries, metric names, and writing samples. It tries the next node if one fails.
  - `StoreUnavailable` (class): Raised when a metrics or log store cannot be reached or returns 5xx.
  - `Sample` (class): Single instant metric sample.
  - `Series` (class): Time series of metric samples.
  - `MetricsClient` (class): Read client for VictoriaMetrics PromQL HTTP API with node failover.
  - `call_instant_by_name()` (function): Call ``metrics.instant_by_name`` when available, else fall back to per-name ``instant`` for test stubs.
  - `victoria_auth()` (function): Basic-auth pair for VictoriaMetrics, or None when no password secret is set.
- **`nodes.py`**: Helper code for this area.
  - `NodePool` (class): Node order for failover: healthy nodes first, and a node that failed is skipped for retry_s seconds instead of making every request wait for it again.
- **`timing.py`**: Helper code for this area.
  - `StoreTiming` (class): Per-request accumulator for VictoriaMetrics and ClickHouse timing.
- **`traces.py`**: Application traces (phase 2): services, the service map, trace lists and single traces.
  - `ServiceStat` (class): A data shape used in this file.
  - `OperationStat` (class): A data shape used in this file.
  - `Edge` (class): A data shape used in this file.
  - `TraceQuery` (class): A data shape used in this file.
  - `TraceSummary` (class): A data shape used in this file.
  - `Span` (class): A data shape used in this file.
  - `TraceStore` (class): A data shape used in this file.
  - `safe_label()` (function): A service or operation name used inside PromQL: refuse anything that could break out.
  - `to_dict()` (function): A helper used by the rest of this area.
  - `RealTraceStore` (class): VictoriaMetrics for numbers and the service map, ClickHouse for the traces themselves.
  - `service_app_map()` (function): Service name → app id, from each app's tracing block (also for apps with tracing off).
  - `service_graph_links()` (function): ``calls`` links between apps seen in the service graph (client app → server app).

#### `backend/sentinel/versions/`

Version, certificate and configuration drift: compares what each server runs with its group and with the YAML targets.

- **`__init__.py`**: Marks this folder as a Python package.
- **`drift.py`**: Version, certificate and configuration drift.
  - `VersionItem` (class): One installed version on one host or component.
  - `DriftFinding` (class): A host whose version differs from its group or from the target.
  - `CertInfo` (class): A TLS certificate: subject, issuer and expiry date.
  - `drift()` (function): Detect peer drift (Rule A) and target drift (Rule B), deduplicated per host+category.
  - `load_eol_table()` (function): Reads the end-of-life dates.
  - `eol()` (function): Says whether a product version is past or near its end of life.
  - `dedupe_certs()` (function): Deduplicate certificates by fingerprint and flag SHA-1/MD5 signatures or TLS 1.0/1.1.
- **`host_os.py`**: Operating system of each server, as the probe reports it in its SBOM upload.
  - `os_label()` (function): (label shown, eol.yaml product, eol.yaml version) for a reported OS.
  - `host_groups()` (function): host -> (app, group id, role).
  - `sbom_os()` (function): The probe's OS properties from metadata.component.properties, or None.
  - `record_host_os()` (function): A helper used by the rest of this area.

### Database migrations (`backend/migrations/`)

Alembic database migrations. Each file in `versions/` changes the PostgreSQL tables one step; `alembic upgrade head` applies them all in order.

- `0001_audit.py`: create audit_events table
- `0002_alerts.py`: create alert_rules, alerts and maintenance_windows tables
- `0003_settings.py`: create settings table
- `0004_requests.py`: create requests table
- `0005_problems.py`: create problems and changes tables
- `0006_baselines.py`: create baselines table
- `0007_log_patterns.py`: create log_patterns table
- `0008_dashboards.py`: create dashboards table
- `0009_login_failures.py`: create login_failures table
- `0010_action_runs.py`: create action_runs table
- `0011_log_pattern_flags.py`: add last_seen and flag to log_patterns
- `0012_align_models.py`: align schema with the ORM models: JSON columns NOT NULL, index on changes.ci
- `0013_pack_facts.py`: add pack_facts table for app versions and licences
- `0014_agents.py`: Add agents fleet table.
- `0015_host_changes.py`: Add host_changes table.
- `0016_cve_findings.py`: Add cve_findings table.
- `0017_cve_host_change_indexes.py`: Add the lookup indexes that the cve_findings and host_changes models declare.
- `0018_retention_indexes.py`: Indexes for the time and status filters, and requests.created_at.
- `0019_alert_ack_oncall.py`: Alert acknowledgement and escalation columns, and the on-call rota table.
- `0020_discovered_links.py`: Links SENTINEL discovers itself (Avi pool members and others) for the estate map.
- `0021_pack_facts_kind_index.py`: Add index on pack_facts(kind) for estate, counts and licences queries.
- `0022_verdict_root_missed.py`: Real root on rejected problems, and incidents SENTINEL did not detect.
- `0023_open_issues.py`: Open Jira and GitHub issues per app (the Open issues view, filled by the sync_issues job).
- `0024_anomalies.py`: Add anomalies table plus entity on baselines and component on log_patterns.
- `0025_db_queries_and_saved_searches.py`: Add db_query_stats and saved_searches tables.
- `0026_subscriptions.py`: Add the subscriptions table (people follow apps for the daily digest).
- `0027_plan19_tables.py`: Plan 19 tables: baselines, log_template_state, renewals, and audit_events hash chain columns.
- `0028_ingest_event_ids.py`: Create ingest_event_ids table for idempotent webhook intake (Final Plan A8).
- `0029_view_usage.py`: Create view_usage table for per-user UI view usage tracking.
- `0030_alerts_open_component.py`: Partial index for open alerts by component (final plan F4 / Plan 20 Q7).
- `0031_alert_noise.py`: Add noise flag to alerts table for alert precision tracking (R14 / E5.2).

### Tools (`backend/tools/`)

- **`loadgen.py`**: Sends fake load to test how much SENTINEL can handle.
- **`make_inventory.py`**: Creates inventory YAML files from a list of hosts.

### Backend tests (`backend/tests/`)

pytest tests. The folders mirror `backend/sentinel/`. Run them with `pytest -q`. Each folder tests the matching folder of `backend/sentinel/`.

| Folder | Test files | Tests |
|---|---|---|
| `backend/tests/` | 55 | 206 |
| `backend/tests/actions/` | 4 | 27 |
| `backend/tests/ai/` | 5 | 12 |
| `backend/tests/alerts/` | 5 | 20 |
| `backend/tests/api/` | 60 | 165 |
| `backend/tests/approvals/` | 2 | 5 |
| `backend/tests/auth/` | 4 | 26 |
| `backend/tests/collect/` | 18 | 83 |
| `backend/tests/connectors/` | 1 | 4 |
| `backend/tests/correlate/` | 5 | 35 |
| `backend/tests/demo/` | 9 | 38 |
| `backend/tests/discovery/` | 2 | 12 |
| `backend/tests/e2e/` | 4 | 5 |
| `backend/tests/exceldash/` | 4 | 21 |
| `backend/tests/health/` | 3 | 17 |
| `backend/tests/history/` | 1 | 1 |
| `backend/tests/inventory/` | 13 | 50 |
| `backend/tests/issues/` | 1 | 7 |
| `backend/tests/itsm/` | 1 | 4 |
| `backend/tests/jobs/` | 11 | 68 |
| `backend/tests/journeys/` | 3 | 13 |
| `backend/tests/logs/` | 1 | 3 |
| `backend/tests/oncall/` | 2 | 7 |
| `backend/tests/packs/` | 18 | 62 |
| `backend/tests/perf/` | 1 | 2 |
| `backend/tests/predict/` | 6 | 14 |
| `backend/tests/readiness/` | 2 | 8 |
| `backend/tests/reports/` | 1 | 5 |
| `backend/tests/secrets/` | 3 | 9 |
| `backend/tests/security/` | 1 | 1 |
| `backend/tests/stores/` | 5 | 36 |
| `backend/tests/tracing/` | 1 | 8 |
| `backend/tests/versions/` | 2 | 8 |

## Probe (`probe/`)

A small Python program installed next to the OpenTelemetry agent on each server. It runs checks the agent cannot do and sends the results to the gateway.


#### `probe/sentinel_probe/`

The probe's code.

- **`__init__.py`**: SENTINEL lightweight host probe (Python stdlib only).
- **`__main__.py`**: Main entry point for sentinel-probe.
  - `run_with_timeout()` (function): Runs one check but gives up if it takes too long.
  - `run_once()` (function): Runs every check once and sends the results.
  - `upload_sbom()` (function): Sends the host's software list (SBOM) for CVE scanning.
  - `upload_connections()` (function): Send this host's established connections for dependency discovery.
  - `launch_collector()` (function): Starts the OpenTelemetry agent with the right settings.
  - `main()` (function): Starts the probe and repeats the checks on a timer.
- **`config.py`**: Probe configuration loader.
  - `ProbeConfig` (class): The probe's settings: gateway address, checks to run, timeouts.
- **`otlp.py`**: Minimal OTLP/HTTP JSON encoder & sender using urllib.request.
  - `build_metrics_payload()` (function): Packs check results into the OTLP metrics format.
  - `build_logs_payload()` (function): Packs events into the OTLP logs format.
  - `post_json()` (function): Sends a payload to the gateway over HTTPS.
- **`secrets.py`**: Ingest token for the probe and the collector it launches.
  - `TokenUnavailable` (class): Error raised when the ingest token cannot be fetched.
  - `fetch_from_ccp()` (function): Fetches a secret from CyberArk CCP using the host's client certificate.
  - `ingest_token()` (function): Gets the token the probe needs to send data to the gateway.

#### `probe/sentinel_probe/checks/`

One file per probe check.

- **`__init__.py`**: Probe check modules.
- **`cert_store.py`**: Read-only Windows certificate store (`certutil -store My`) metadata parser (Plan 19 Step 7).
  - `parse_certutil_store()` (function): Parse `certutil -store My` output into `[{subject, thumbprint, not_after, days_left}]`.
  - `check_cert_store_windows()` (function): Read metadata from Windows LocalMachine My certificate store (no private keys).
  - `check_cert_paths()` (function): Read NotAfter / days_left from local PEM certificate files using stdlib ssl only.
- **`connections.py`**: Established TCP connections of this host, for dependency discovery.
  - `parse_proc_net()` (function): (established (local ip, local port, remote ip, remote port), listening ports).
  - `parse_windows_json()` (function): Rows from Get-NetTCPConnection | ConvertTo-Json (one object or a list).
  - `aggregate()` (function): Group connections by peer and service port.
  - `collect_connections()` (function): A helper used by the rest of this area.
- **`handles.py`**: Open file handles check.
  - `parse_file_nr()` (function): Reads how many file handles Linux has in use.
  - `check_handles()` (function): Warns when open file handles get close to the limit.
- **`host_depth.py`**: Host depth checks: TCP retransmission ratio, patch age, and boot time (stdlib only).
  - `parse_tcp_retrans_pct()` (function): Return TCP RetransSegs / OutSegs percentage from Linux ``/proc/net/snmp`` text.
  - `parse_windows_hotfix_days()` (function): Return days since the most recent Windows hotfix from JSON or text ``Get-HotFix`` output.
  - `parse_linux_patch_days()` (function): Return days since the given Linux patch timestamp (epoch seconds string).
  - `parse_proc_stat_btime()` (function): Parse ``btime`` epoch seconds from Linux ``/proc/stat`` text.
  - `get_boot_time()` (function): Return host boot time as Unix epoch seconds (Linux ``/proc/stat``, Windows fallback).
  - `check_boot_time()` (function): A helper used by the rest of this area.
  - `check_tcp_retrans()` (function): A helper used by the rest of this area.
- **`jenkins_agent.py`**: Read-only Jenkins agent script parser (`agent.bat` / `agent.sh`).
  - `parse_agent_script()` (function): Extract safe non-secret fields from a Jenkins agent launch script.
  - `check_jenkins_agent_files()` (function): Inspect configured script paths; return safe metadata with ``file_ok`` flag.
- **`localhost.py`**: Localhost HTTP health and latency check.
  - `check_localhost()` (function): Times the app on localhost and through the VIP, to tell an app problem from a network one.
- **`nas.py`**: NAS latency check (stat, list, read, bounded write+delete).
  - `check_nas()` (function): Times a small write and read on the NAS mount.
- **`ntp.py`**: NTP offset check using fixed argument lists without a subshell.
  - `check_ntp()` (function): Clock offset in ms.
- **`packages.py`**: Installed packages inventory -> CycloneDX 1.5 SBOM.
  - `collect_packages()` (function): Lists the installed packages on the host.
  - `os_info()` (function): This host's operating system: name, id, version and build (empty when unknown).
  - `parse_os_release()` (function): A helper used by the rest of this area.
  - `build_cyclonedx_sbom()` (function): Turns the package list into a standard SBOM file.
- **`paths.py`**: Read-only network path probe checks (DNS + TCP + optional TLS, stdlib only).
  - `check_path()` (function): Run DNS resolve + TCP connect check for one connectivity path.
- **`services.py`**: Read-only host service / systemd unit checks (Plan 19 Step 7, stdlib only).
  - `parse_sc_query_state()` (function): Return `'running'`, `'stopped'`, or `'unknown'` from Windows `sc query` output.
  - `parse_systemctl_active()` (function): Return `'running'`, `'stopped'`, or `'unknown'` from `systemctl is-active` output.
  - `check_services()` (function): Check listed Windows services or Linux systemd units.
- **`tcp.py`**: TCP connection state counts.
  - `parse_proc_net_tcp()` (function): Reads Linux's table of open TCP connections.
  - `count_windows_states()` (function): State counts from Get-NetTCPConnection | Select State | ConvertTo-Json.
  - `check_tcp()` (function): Counts TCP connections by state (for example too many TIME_WAIT).
- **`watch.py`**: Watched file change detector (size, mtime, SHA-256 only; never reads file contents into logs).
  - `scan_watched_files()` (function): Notices when watched configuration files change.

## Frontend (`frontend/`)

The web UI, written in React and TypeScript and built with Vite.

| File | What it is |
|---|---|
| `frontend/package.json` | The UI's packages and commands (`npm run dev`, `build`, `test`, `e2e`). |
| `frontend/vite.config.ts` | Vite settings; in development it forwards `/api` calls to the backend on port 8000. |
| `frontend/playwright.config.ts` | Browser test settings; starts the backend and the UI for the tests. |
| `frontend/index.html` | The single HTML page the app loads into. |

### Start, sign-in, shared parts and the shell


#### `frontend/src/`

The source code of the UI. `main.tsx` starts it, `App.tsx` decides which screen to show for each address.

- **`App.tsx`**: The router: decides which screen to show for each address, behind the sign-in gate.
- **`main.tsx`**: Starts the React app in the page.

#### `frontend/src/api/`

One helper for calling the backend API.

- **`client.ts`**: `apiFetch`: calls the backend with the session cookie and the CSRF token. Also exports: `getEnv`, `setEnv`, `initialEnv`, `prefixesAfterWrite`.
- **`queryClient.ts`**: Used by the screens. Also exports: `LIVE_TILE_REFRESH_MS`, `makeQueryClient`, `clearPersistedQueryCache`, `apiKey`.

#### `frontend/src/auth/`

The sign-in page and the code that remembers who is signed in.

- **`AuthGate.tsx`**: Shows the sign-in page until you are signed in, then the app.
- **`LoginPage.tsx`**: The sign-in page.
- **`ServiceUnavailablePage.tsx`**: Used by the screens.
- **`UserContext.tsx`**: Used by the screens.
- **`useSession.ts`**: Remembers who is signed in and handles sign-out.

#### `frontend/src/shared/`

Building blocks used by many screens: tables, charts, status pills, empty and error messages, the loading hook.

- **`AiPanel.tsx`**: The 'AI suggestion / Explain' box.
- **`BarChart.tsx`**: Simple bar chart (vertical or horizontal) used by the App dashboards view.
- **`CapacityBar.tsx`**: A bar that shows how full something is.
- **`ChartWithBreakdown.tsx`**: Used by the screens.
- **`ConsolePrimitives.tsx`**: Used by the screens. Also exports: `Meter`, `CellGrid`, `AvailabilityCalendar`, `ColumnsChart`.
- **`DataTable.tsx`**: The table used everywhere, with click-to-sort columns.
- **`Donut.tsx`**: A small ring chart.
- **`EmptyState.tsx`**: The grey message shown when a list is empty.
- **`EntityLink.tsx`**: A link to an app, component, host or database page. Also exports: `entityPath`, `nodePath`.
- **`FixRequestButton.tsx`**: The 'Request' button for a fix action on a component or host page.
- **`FollowButton.tsx`**: Used by the screens.
- **`Freshness.tsx`**: Used by the screens.
- **`KpiStrip.tsx`**: Used by the screens. Also exports: `KpiStripSkeleton`.
- **`MapCanvas.tsx`**: Used by the screens.
- **`MiniSparkline.tsx`**: Used by the screens. Also exports: `DistributionBar`.
- **`ScopedChanges.tsx`**: The Changes tab for one app or host.
- **`ScopedLogs.tsx`**: The Logs tab for one app or host.
- **`Skeleton.tsx`**: Used by the screens.
- **`StatTile.tsx`**: A tile with one big number and a label.
- **`StatusPill.tsx`**: The coloured status label (Healthy, Warning, Critical, No data, Maintenance, Disabled).
- **`Tabs.tsx`**: Used by the screens.
- **`Term.tsx`**: Used by the screens.
- **`Tile.tsx`**: Used by the screens.
- **`TimeSeries.tsx`**: A line chart over time (uPlot).
- **`ViewFrame.tsx`**: The frame of every screen: title, buttons, error and 'store not answering' banners.
- **`WhatChangedPanel.tsx`**: Used by the screens.
- **`appCounts.ts`**: The size counts read from each app's API (repositories, projects, controllers) and how they are written as text. Also exports: `countsText`.
- **`columnPrefs.ts`**: Used by the screens. Also exports: `readColumnPrefs`, `writeColumnPrefs`, `orderedKeys`, `visibleKeys`.
- **`delta.ts`**: Used by the screens.
- **`exportSvg.ts`**: Used by the screens. Also exports: `resolveCssVars`, `svgMarkup`, `exportSvgAsPng`.
- **`glossary.ts`**: Used by the screens. Also exports: `GLOSSARY`, `termMeaning`, `termsIn`, `termHeadingProps`.
- **`keepQuery.ts`**: Used by the screens.
- **`labels.ts`**: Used by the screens. Also exports: `sentenceCase`, `labelFor`, `knownCodes`.
- **`mapLinks.ts`**: Used by the screens. Also exports: `linksToDraw`, `pathOf`.
- **`readiness.ts`**: Used by the screens. Also exports: `READINESS_PATH`, `STATE_LABEL`, `useReadiness`, `useCachedReadiness`, `viewIdOf`, `whyEmpty`.
- **`status.ts`**: Turns an up/down probe result into a status for the status label. Also exports: `upToStatus`, `toneVar`.
- **`styles.ts`**: Shared styles: the input box style used in filter bars and forms, and the colour for each log level. Also exports: `inputStyle`, `LOG_LEVEL_COLOR`.
- **`theme.ts`**: Used by the screens. Also exports: `getTheme`, `toggleTheme`.
- **`time.ts`**: Used by the screens. Also exports: `setTimeZone`, `getTimeZone`, `formatTime`, `utcTitle`.
- **`useApi.ts`**: Loads data from one API address and tracks loading, error and degraded states.
- **`useFixRun.ts`**: Runs an approved fix and polls until it finishes.
- **`useRole.ts`**: Used by the screens.
- **`useSearchParam.ts`**: Used by the screens. Also exports: `useSetSearchParam`.
- **`useTimeRange.ts`**: Reads the time range chosen in the header.

#### `frontend/src/shell/`

The frame around every screen: the header, the menu on the left, the clocks, the time-range picker.

- **`AskDrawer.tsx`**: Used by the screens.
- **`Clocks.tsx`**: The four clocks in the header (your regions' time zones). Also exports: `CLOCKS`, `formatClock`.
- **`EnvContext.tsx`**: Used by the screens. Also exports: `useEnv`.
- **`EnvSwitch.tsx`**: Shows staging or production.
- **`FindAsset.tsx`**: Used by the screens.
- **`Footer.tsx`**: The footer on every page: copyright years, company name and licence text.
- **`Header.tsx`**: The top bar.
- **`Layout.tsx`**: Puts the header, menu and screen together; folds the menu on small screens.
- **`Logo.tsx`**: The logo at the top left; hides itself if the image is missing.
- **`NavIcons.tsx`**: Used by the screens. Also exports: `NavIcon`.
- **`QuickSearch.tsx`**: Used by the screens.
- **`RouteSkeleton.tsx`**: Used by the screens.
- **`ScopeContext.tsx`**: Used by the screens. Also exports: `ScopeProvider`, `useGlobalScope`.
- **`Sidebar.tsx`**: The menu on the left.
- **`TimeRange.tsx`**: The time-range picker.
- **`brand.ts`**: Your logo file, company name and licence text in one place: edit this to brand SENTINEL. Also exports: `BRAND`, `copyrightYears`.
- **`favorites.ts`**: Used by the screens. Also exports: `readFavorites`, `writeFavorites`, `toggleFavorite`, `useFavorites`.
- **`nav.ts`**: The menu: groups and items, in order. Also exports: `NAV`, `ALL_NAV_IDS`.
- **`prefetch.ts`**: Used by the screens. Also exports: `VIEW_PREFETCH`, `prefetchView`, `schedulePrefetchView`, `preloadAllChunks`.
- **`useBootstrap.ts`**: Used by the screens.
- **`useNavConfig.ts`**: Used by the screens. Also exports: `openPages`.

### Screens (`frontend/src/views/`)

Each folder is one screen (or a screen and its detail page). The `.test.tsx` files are unit tests for that screen.

| Folder | Screen | Files |
|---|---|---|
| `access-audit/` | Access & audit: who you are signed in as, and the audit log with filters. | `AccessAuditView.test.tsx`, `AccessAuditView.tsx`, `auditDiff.test.ts`, `auditDiff.ts` |
| `actions/` | A screen. | `ActionsView.tsx` |
| `alert-rules/` | Alert rules: the built-in rules, your custom rules, and the form to add one. | `AlertRulesView.tsx` |
| `alerts/` | Alerts & on-call: open alerts and the on-call template download. | `AlertsView.test.tsx`, `AlertsView.tsx` |
| `anomalies/` | A screen. | `AnomaliesView.test.tsx`, `AnomaliesView.tsx` |
| `approvals/` | Approvals: incident and fix-action requests waiting for an operator or manager. | `ApprovalsView.role.test.tsx`, `ApprovalsView.test.tsx`, `ApprovalsView.tsx`, `FixFollowUp.test.tsx` |
| `apps/` | Applications list and the app page (overview, components, logs, changes, ops tab, node groups). | `AiUsagePanel.tsx`, `AppMapTab.test.tsx`, `AppMapTab.tsx`, `AppPage.test.tsx`, `AppPage.tsx`, `AppsList.tsx`, `JenkinsOps.tsx`, `NetworkPathsTab.tsx` |
| `capacity/` | Capacity & runway: days until each disk or resource is full. | `CapacityView.test.tsx`, `CapacityView.tsx` |
| `catalog/` | A screen. | `CatalogView.test.tsx`, `CatalogView.tsx` |
| `changes/` | Changes: ServiceNow changes and host changes on one timeline. | `ChangesView.tsx` |
| `collectors/` | Collectors & agents: which hosts report and which agent version they run. | `CollectorsView.tsx` |
| `console-overview/` | A screen. | `ConsoleOverviewView.test.tsx`, `ConsoleOverviewView.tsx` |
| `correlation/` | A screen. | `CorrelationByAppView.test.tsx`, `CorrelationByAppView.tsx`, `CorrelationView.test.tsx`, `CorrelationView.tsx`, `DiagnosisEvidencePanel.tsx`, `RiskList.tsx`, `VerdictPanel.tsx` |
| `dashboards/` | Dashboards: your own pages of charts, stat tiles and tables. | `DashboardPage.tsx`, `DashboardsView.test.tsx`, `DashboardsView.tsx` |
| `databases/` | Databases list and database page (connections, cache hit, locks, slow queries, backups). | `DatabasePage.tsx`, `DatabasesView.tsx` |
| `dependencies/` | A screen. | `DependenciesView.test.tsx`, `DependenciesView.tsx` |
| `estate/` | A screen. | `EstateView.test.tsx`, `EstateView.tsx`, `Step3Maps.test.tsx` |
| `excel-dashboards/` | App dashboards: charts from one Excel workbook per app, with sort and top-N, PROD/STG aware. | `ChartCard.tsx`, `ExcelDashboardsView.test.tsx`, `ExcelDashboardsView.tsx` |
| `fix-actions/` | Fix actions: the catalogue of one-click fixes, request one, run it after approval. | `FixActionsView.test.tsx`, `FixActionsView.tsx` |
| `health-checks/` | Health checks: every URL and custom check, and the journeys tab. | `HealthChecksView.tsx` |
| `home/` | Home: every application as a tile, totals and open problems. | `HomeKpi.test.tsx`, `HomeView.test.tsx`, `HomeView.tsx`, `Topology.tsx`, `useHealth.ts` |
| `hosts/` | Hosts list and host page (CPU, disks, JVM, processes, logs, changes). | `HostPage.test.tsx`, `HostPage.tsx`, `HostsList.test.tsx`, `HostsList.tsx` |
| `incidents/` | Incidents: past and open problems with evidence and AI explanation. | `IncidentsView.test.tsx`, `IncidentsView.tsx`, `SimilarIncidents.test.tsx`, `SimilarIncidents.tsx` |
| `infra/` | A screen. | `InfraHealthView.test.tsx`, `InfraHealthView.tsx` |
| `inventory/` | Inventory: the YAML and hosts files SENTINEL loaded, and the Reload now button. | `DiscoveredPanel.tsx`, `DriftPanel.test.tsx`, `DriftPanel.tsx`, `InventoryView.test.tsx`, `InventoryView.tsx` |
| `issues/` | A screen. | `IssuesView.test.tsx`, `IssuesView.tsx` |
| `kubernetes/` | Kubernetes: clusters, then namespaces, workloads and pods. | `ClusterPage.tsx`, `KubernetesView.test.tsx`, `KubernetesView.tsx`, `NamespacePage.tsx`, `WorkloadPage.tsx` |
| `leadership/` | A screen. | `LeadershipSummary.tsx`, `LeadershipView.test.tsx`, `LeadershipView.tsx`, `SharedInfraPanel.tsx`, `types.ts` |
| `licences/` | Certificates & licences: what expires soon. | `LicencesView.test.tsx`, `LicencesView.tsx` |
| `logs/` | Logs: search, filters, facets and volume chart; create an alert from a search. | `LogsView.test.tsx`, `LogsView.tsx`, `tail.test.ts`, `tail.ts` |
| `maintenance/` | Maintenance windows: list and the New window form. | `MaintenanceView.role.test.tsx`, `MaintenanceView.test.tsx`, `MaintenanceView.tsx` |
| `management/` | Management summary: incidents, changes, availability and MTTR per app. | `ManagementHubView.tsx`, `ManagementView.test.tsx`, `ManagementView.tsx`, `MissedPanel.tsx` |
| `metrics/` | Metrics explorer: PromQL query with name suggestions, chart or table, add to dashboard. | `MetricsHubView.tsx`, `MetricsView.test.tsx`, `MetricsView.tsx` |
| `network-edge/` | Network edge (Avi): virtual services, pool members, response time. | `NetworkEdgeView.test.tsx`, `NetworkEdgeView.tsx` |
| `platform-health/` | Platform health: SENTINEL's own stores, jobs, backups, collectors and the self-check. | `PlatformHealthView.tsx`, `SelfSloTable.test.tsx`, `SelfSloTable.tsx` |
| `problems/` | Problems: open problems with root cause, confidence and evidence. | `ProblemsView.tsx` |
| `readiness/` | A screen. | `ReadinessView.test.tsx`, `ReadinessView.tsx` |
| `reports/` | Scheduled reports: schedules, recipients and previews. | `ReportsHubView.tsx`, `ReportsView.test.tsx`, `ReportsView.tsx` |
| `scorecard/` | A screen. | `ScorecardView.test.tsx`, `ScorecardView.tsx` |
| `security/` | Security & EOL: CVE findings and end-of-life components. | `SecurityView.test.tsx`, `SecurityView.tsx` |
| `settings/` | Settings: AI, ServiceNow and Jenkins addresses, and the preflight check. | `FeaturesView.test.tsx`, `FeaturesView.tsx`, `SettingsHubView.tsx`, `SettingsView.tsx`, `TuningPanel.test.tsx`, `TuningPanel.tsx` |
| `slos/` | SLOs: availability against target and error budget left. | `SlosView.tsx` |
| `status/` | Status page: a simple up/down list for every app. | `StatusView.test.tsx`, `StatusView.tsx`, `overall.ts` |
| `storage/` | Storage (NAS): shares, space used, days until full, latency. | `StorageView.test.tsx`, `StorageView.tsx` |
| `traces/` | A screen. | `AppTransactions.tsx`, `ServicesView.tsx`, `TracesView.test.tsx`, `TracesView.tsx`, `TracingView.tsx`, `types.ts` |
| `versions/` | Versions & drift: versions by category, drift from group or target, config drift. | `VersionsView.test.tsx`, `VersionsView.tsx` |

### Browser tests (`frontend/e2e/`)

Playwright browser tests: they open the real app in Chromium and click through it.

- **`demo.spec.ts`**: Browser test.
- **`excel-dashboards.spec.ts`**: Browser test.
- **`features.spec.ts`**: Turning switches on and off and checking the screens follow.
- **`full.spec.ts`**: Opens every menu item and checks it loads without errors.
- **`leadership.spec.ts`**: Browser test.
- **`perf.spec.ts`**: Browser test.
- **`phase1.spec.ts`**: Sign-in, home, apps and the first screens.
- **`prod-readonly.spec.ts`**: A read-only check that is safe to run against production after go-live.
- **`views-depth.spec.ts`**: Goes into detail pages: app, host, database, Kubernetes, incidents.

## Inventory, checks, config and versions


#### `inventory-example/`

Example inventory: one YAML file per application plus `shared.yaml`. Copy this folder, fill in your real hosts and URLs, and point `SENTINEL_INVENTORY_DIR` at it.


#### `checks-example/`

Example custom check. Any Python file here that prints the standard JSON result becomes a check.


#### `config/`

Configuration templates: the environment file, the list of secret names, and the log redaction rules.

- **`config/excel-charts.yaml`**: Example or settings file.
- **`config/excel-visible-columns.txt`**: Example or settings file.
- **`config/local-users.yaml.example`**: Example or settings file.
- **`config/probe.json`**: Example or settings file.
- **`config/redaction.yaml`**: Patterns that hide passwords, tokens and keys in logs before they are stored.
- **`config/secrets.local.env`**: Example or settings file.
- **`config/secrets.local.env.example`**: Example or settings file.
- **`config/secrets.yaml`**: The names of the secrets and which CyberArk safe and object hold each one (no secret values).
- **`config/sentinel.env`**: Example or settings file.
- **`config/sentinel.env.example`**: Every setting with an example value. Copy it to `sentinel.env` and fill it in.

#### `versions/`

End-of-life dates for operating systems and products, used by the Security & EOL screen.


## Deploy (`deploy/`)

Everything needed to install SENTINEL on the servers without internet access.


## Docs (`docs/`)

Guides for people: the production runbook, the inventory guide, the Excel dashboards guide and the go-live checklist.

- **`RUNBOOK.md`**: Day-to-day operations: services, health checks, logs, upgrade and rollback, data retention and background jobs.
- **`inventory.md`**: How to write the inventory YAML files.
- **`excel-dashboards.md`**: How to write the per-app Excel workbooks for the App dashboards view.
- **`go-live-checklist.md`**: The steps left before staging and production: settings, secrets, ports, tests and the sign-off list.

## How a request travels (example)

When you open an app page in the browser:

1. `frontend/src/App.tsx` sees the address `/apps/jenkins` and shows `views/apps/AppPage.tsx`.
2. The page calls `useApi('/api/apps/jenkins')` from `shared/useApi.ts`, which uses `api/client.ts` to send the request with your session cookie.
3. In the backend, `auth/roles.py` checks you are signed in and allowed to see it.
4. The matching function in `backend/sentinel/api/apps.py` reads the inventory (`inventory/loader.py`), the statuses (`health/`) and metrics (`stores/metrics.py`).
5. The answer goes back as JSON and the page draws it with `shared/DataTable.tsx`, `StatusPill.tsx` and `TimeSeries.tsx`.
6. Meanwhile `worker.py` keeps the data fresh: pollers write metrics every minute, the alert engine checks rules, and correlation groups alerts into problems.
