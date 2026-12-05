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
  - `record()` (function): Append a new immutable audit event and commit it.
  - `list_events()` (function): Return audit events newest first, optionally filtered by actor, action prefix and time range.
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
- **`envscope.py`**: Makes the PROD/STG toggle work. It reads which environment the browser asked for, keeps only that environment's apps, servers and clusters, and builds the filters that stop the other environment's metrics and logs from showing.
  - `allowed_environments()` (function): Environments people may switch between on this install.
  - `env_from_request()` (function): The environment for one request: the header when allowed, else the install's first one.
  - `EnvScopeMiddleware` (class): Pure ASGI middleware: sets ``current_env`` for each HTTP request.
  - `filter_inventory()` (function): A copy of ``inv`` holding only the items of ``env``.
  - `Scope` (class): What the current request may show, built from the (already filtered) inventory.
  - `series_filter()` (function): VictoriaMetrics ``extra_filters`` that keep only this environment's series.
  - `sample_in_scope()` (function): For code that reads raw samples: does this series belong to the scope?
  - `fact_in_scope()` (function): A pack fact (version, licence) whose key may be a host or component of either env.
  - `request_scopes()` (function): (this environment's scope, the whole inventory's scope).
  - `request_scope()` (function): The Scope for the current request (everything when no environment is set).
  - `scoped_instant()` (function): ``metrics.instant`` limited to the scope's series (server-side when the client supports it).
  - `scoped_range()` (function): ``metrics.range`` limited to the scope's series (server-side when the client supports it).
- **`errors.py`**: Error types shared across the code.
  - `NotConfigured` (class): Raised when an external integration or poller is not configured.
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
  - `SecurityHeadersMiddleware` (class): Attach standard HTTP security headers to every response.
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
  - `RequestObservabilityMiddleware` (class): Propagate X-Request-ID and record API self-monitoring metrics.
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
  - `make_client()` (function): Create a synchronous httpx.Client with verified TLS.
- **`retention.py`**: Daily purge of old history in PostgreSQL.
  - `purge_old_history()` (function): Delete closed history older than the retention settings.
  - `close_stuck_runs()` (function): Mark fix runs that have said "running" for too long as failed.
- **`serve.py`**: Starts the production web server (HTTPS on port 8443 with your TLS certificate).
  - `build_uvicorn_kwargs()` (function): Build uvicorn.run keyword arguments, enforcing TLS in prod.
  - `main()` (function): Starts Uvicorn with HTTPS for production.
- **`settings_store.py`**: Saves settings changed in the UI to the database and hides secret values when they are shown.
  - `SettingRow` (class): Key-value settings stored in PostgreSQL.
  - `redact_settings()` (function): Returns the settings with secret values replaced by stars, safe to show on screen.
  - `load_all_settings()` (function): Reads every saved settings section from the database.
  - `save_section()` (function): Saves one settings section to the database.
- **`setup_check.py`**: Start-up checks that refuse unsafe settings in production (for example the fake directory or secrets in env variables).
  - `Gap` (class): One missing or unsafe setting found by the start-up check.
  - `needed_secrets()` (function): Secret name -> what uses it.
  - `run()` (function): Runs every start-up check and returns the gaps found.
  - `blocking()` (function): Picks out the gaps that must stop production from starting.
  - `render()` (function): Turns the gaps into readable text for the log.
- **`slo.py`**: Service level objectives: error budget and burn-rate maths.
  - `SLO` (class): An SLO: the target percentage and the time window.
  - `burn()` (function): Compute SLO error budget remaining and fast/slow burn rates, excluding disabled time.
- **`smoke.py`**: A quick end-to-end check run after install or upgrade.
  - `SmokeCheck` (class): One step of the smoke check and its result.
  - `run_smoke()` (function): Run non-destructive post-deploy smoke checks against a live SENTINEL URL.
- **`switches.py`**: The on/off and pause switches for every app, component, view, collector, job and rule.
  - `invalidate_switch_cache()` (function): Forget the cached admin switch entries (called after every save).
  - `SwitchState` (class): The resolved on/off state for one switch key.
  - `Switches` (class): Resolved switch states for the current request or worker tick.
  - `switches_for()` (function): Build a Switches resolver from inventory YAML and admin DB overrides.
  - `switches_for_request()` (function): Resolve and cache Switches on ``request.state`` for the duration of a request.
  - `save_switch()` (function): Persist an admin switch change and write an audit row.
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
  - `resolve_script()` (function): Resolve an allow-listed script strictly inside inventory_dir/actions/.
  - `JenkinsExecutor` (class): Trigger and poll a parameterized Jenkins job.
  - `WinRmExecutor` (class): Run an allow-listed script from inventory actions/ over WinRM.
  - `SshExecutor` (class): Run an allow-listed script from inventory actions/ over SSH.
- **`runner.py`**: Runs an approved fix action in the background and records its output and result.
  - `ActionRunRow` (class): Persisted execution record of an approved fix action.
  - `TooManyRuns` (class): Raised when a fix action hits the 3-runs-per-hour circuit breaker.
  - `ActionRun` (class): One run of a fix action: who ran it, the state and the output.
  - `ActionRunner` (class): Executes approved allow-listed fix actions with a 3/hour circuit breaker.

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
  - `AlertRow` (class): PostgreSQL storage for alert history.
  - `AlertEngine` (class): Evaluates alert rules every 60s with pending/resolving/flapping state machine.
- **`notify.py`**: Email delivery for alerts, manager notices and reports.
  - `send_email()` (function): Send one email.
  - `send()` (function): Send an alert notification email.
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
- **`alerts.py`**: Alert rules: list the built-in and custom rules, add, change or delete a custom rule.
  - `AlertRuleBody` (class): A custom alert rule from the 'Add rule' form, checked field by field.
  - `list_rules()` answers `GET /api/alerts/rules`: Reads data for the screen at this address.
  - `create_rule()` answers `POST /api/alerts/rules`: Creates or runs data for the screen at this address.
- **`approvals.py`**: Approvals: the requests waiting for an operator or manager, and the approve, reject and emergency buttons.
  - `ActionBody` (class): An approve or reject click, with an optional comment.
  - `list_requests()` answers `GET /api/approvals`: Reads data for the screen at this address.
  - `approve_request()` answers `POST /api/approvals/{req_id}/approve`: Creates or runs data for the screen at this address.
  - `reject_request()` answers `POST /api/approvals/{req_id}/reject`: Creates or runs data for the screen at this address.
  - `override_request()` answers `POST /api/approvals/{req_id}/override`: Creates or runs data for the screen at this address.
- **`apps.py`**: Applications: the list of apps with their status, and each app page (components, node groups, signals, logs, changes).
  - `app_counts()` (function): Latest size counts per app: {app: [{key, label, value, updated_at}]}.
  - `list_apps()` answers `GET /api/apps`: Reads data for the screen at this address.
  - `get_app()` answers `GET /api/apps/{app_id}`: Reads data for the screen at this address.
  - `get_app_key_signals()` answers `GET /api/apps/{app_id}/key`: Reads data for the screen at this address.
  - `get_app_group()` answers `GET /api/apps/{app_id}/groups/{group_id}`: Reads data for the screen at this address.
- **`ask.py`**: Ask SENTINEL: sends your question and the current context to the internal AI.
  - `AskBody` (class): The question typed into Ask SENTINEL.
  - `post_ask()` answers `POST /api/ask`: Creates or runs data for the screen at this address.
- **`audit.py`**: The audit log, with filters by person, action and time.
  - `get_audit()` answers `GET /api/audit`: Reads data for the screen at this address.
- **`auth.py`**: Sign in, sign out, and 'who am I'.
  - `LoginFailureRow` (class): Shared sign-in failure log for rate limiting across instances.
  - `LoginBody` (class): What the sign-in form sends: user name and password.
  - `login()` answers `POST /api/auth/login`: Creates or runs data for the screen at this address.
  - `me()` answers `GET /api/auth/me`: Reads data for the screen at this address.
  - `logout()` answers `POST /api/auth/logout`: Creates or runs data for the screen at this address.
- **`avi_nas.py`**: Avi virtual services and NAS shares (used by Network edge and Storage).
  - `get_avi_nas()` answers `GET /api/avi-nas`: Reads data for the screen at this address.
- **`capacity.py`**: Capacity forecasts: days left until disks and resources are full.
  - `order_capacity_items()` (function): Order capacity forecast items by soonest hits_limit_at, with None last.
  - `get_capacity()` answers `GET /api/capacity`: Reads data for the screen at this address.
- **`changes.py`**: Changes: ServiceNow change requests and host changes, past and upcoming.
  - `list_changes()` answers `GET /api/changes`: Reads data for the screen at this address.
- **`checks.py`**: Health checks: URL checks and custom check results.
  - `list_checks()` answers `GET /api/checks`: Reads data for the screen at this address.
- **`dashboards.py`**: Your own dashboards: list, create, change and delete them.
  - `PanelSpec` (class): One dashboard panel: title, queries, kind (line, stat or table) and unit.
  - `DashboardBody` (class): What is saved for a dashboard: title, shared or not, and up to 30 panels.
  - `DashboardRow` (class): The database table that holds dashboards.
  - `list_dashboards()` answers `GET /api/dashboards`: Reads data for the screen at this address.
  - `create_dashboard()` answers `POST /api/dashboards`: Creates or runs data for the screen at this address.
  - `update_dashboard()` answers `PUT /api/dashboards/{dash_id}`: Replaces data for the screen at this address.
- **`databases.py`**: Databases: the list, and each database's connections, cache hit, locks, slow queries and backups.
  - `list_databases()` answers `GET /api/databases`: Reads data for the screen at this address.
  - `get_database()` answers `GET /api/databases/{db_id:path}`: Reads data for the screen at this address.
- **`demo.py`**: Demo mode data, read-only.
  - `demo_get()` answers `GET /api/demo/{view:path}`: Reads data for the screen at this address.
  - `demo_write_forbidden()` (function): Stops any change to demo data from being saved.
- **`estate.py`**: Estate-wide overview API (GET /api/estate).
  - `get_estate()` answers `GET /api/estate`: Reads data for the screen at this address.
- **`excel_dash.py`**: API endpoints for per-app Excel dashboards.
  - `list_excel_dashboards()` answers `GET /api/excel-dashboards`: Reads data for the screen at this address.
  - `get_excel_dashboard()` answers `GET /api/excel-dashboards/{app_id}`: Reads data for the screen at this address.
- **`explain.py`**: 'Explain this' for a problem or component, written by the internal AI from the evidence.
  - `ExplainBody` (class): What to explain: a problem or a component.
  - `explain()` answers `POST /api/explain`: Creates or runs data for the screen at this address.
- **`fleet.py`**: Agent fleet health API (GET /api/fleet).
  - `get_fleet()` answers `GET /api/fleet`: Reads data for the screen at this address.
- **`health.py`**: Health of SENTINEL itself (`/api/health`), used by the Avi VIP and the smoke check.
  - `get_health()` answers `GET /api/health`: Reads data for the screen at this address.
- **`history.py`**: Past incidents that look like a current problem.
  - `list_history()` answers `GET /api/history`: Reads data for the screen at this address.
- **`hosts.py`**: Hosts: the list and each host page (CPU, memory, disks, JVM, processes).
  - `cpu_busy_by_host_and_core()` (function): Busy percent per host and core.
  - `mem_used_by_host()` (function): Used memory percent per host (the ``used`` state when the metric is split by state).
  - `list_hosts()` answers `GET /api/hosts`: Reads data for the screen at this address.
  - `get_host()` answers `GET /api/hosts/{host}`: Reads data for the screen at this address.
- **`inbox.py`**: Alerts inbox (open alerts) and the on-call Excel template.
  - `InboxItem` (class): One alert in the inbox, with acknowledge, snooze and escalation state.
  - `check_escalations()` (function): Escalate unacknowledged, unsnoozed critical items once they are ``after`` old.
  - `download_template()` answers `GET /api/oncall/template`: Reads data for the screen at this address.
  - `list_inbox()` answers `GET /api/inbox`: Reads data for the screen at this address.
  - `acknowledge_alert()` answers `POST /api/inbox/{alert_id}/ack`: Take ownership of an open alert.
  - `get_current_oncall()` answers `GET /api/oncall/current`: Reads data for the screen at this address.
  - `upload_rota()` answers `POST /api/oncall/rota`: Upload the on-call rota (the downloaded template filled in) as the raw request body.
- **`ingest.py`**: SBOM ingest endpoint (POST /api/ingest/sbom).
  - `require_ingest_token()` (function): Accept only a valid ingest token (agents, probes and the rollout tools).
  - `fleet_state()` answers `GET /api/ingest/fleet-state/{host}`: State of one host for the rollout tools' "wait until reporting" step.
  - `ingest_sbom()` answers `POST /api/ingest/sbom`: Creates or runs data for the screen at this address.
- **`inventory.py`**: Inventory status and the 'Reload now' button.
  - `get_inventory()` answers `GET /api/inventory`: Reads data for the screen at this address.
  - `reload_inventory()` answers `POST /api/inventory/reload`: Creates or runs data for the screen at this address.
- **`inventory_view.py`**: The inventory screen: which YAML files were loaded and any errors in them.
  - `list_inventory_files()` answers `GET /api/inventory/files`: Reads data for the screen at this address.
  - `get_inventory_file()` answers `GET /api/inventory/files/{app_id}`: Reads data for the screen at this address.
- **`jenkins_ops.py`**: Jenkins operations screen API (GET /api/apps/jenkins/ops).
  - `get_jenkins_ops()` answers `GET /api/apps/jenkins/ops`: Reads data for the screen at this address.
- **`journeys.py`**: Synthetic journeys: their latest runs and steps.
  - `get_journey_screenshot()` answers `GET /api/journeys/shot/{run_id}/{step_id}`: Reads data for the screen at this address.
  - `get_journeys()` answers `GET /api/journeys/{app_id}`: Reads data for the screen at this address.
- **`kubernetes.py`**: Kubernetes screens: clusters (from app files and `shared.yaml`), then namespaces, workloads and pods.
  - `list_clusters()` answers `GET /api/kubernetes`: Reads data for the screen at this address.
  - `get_cluster_detail()` answers `GET /api/kubernetes/{cluster}`: Reads data for the screen at this address.
  - `get_namespace_detail()` answers `GET /api/kubernetes/{cluster}/namespaces/{ns}`: Reads data for the screen at this address.
  - `get_workload_detail()` answers `GET /api/kubernetes/{cluster}/namespaces/{ns}/workloads/{name}`: Reads data for the screen at this address.
- **`licences.py`**: Certificates and licences that expire soon.
  - `get_licences()` answers `GET /api/licences`: Reads data for the screen at this address.
- **`logs.py`**: Log search: matching lines, facets and the volume chart (reads ClickHouse).
  - `search_logs()` answers `GET /api/logs`: Reads data for the screen at this address.
  - `log_volume()` answers `GET /api/logs/volume`: Matching lines per time bucket (about 60 buckets over the range).
  - `log_facets()` answers `GET /api/logs/facets`: Top values of app, component, host and level among the matching lines.
- **`maintenance.py`**: Maintenance windows: list, create and end them.
  - `MaintenanceBody` (class): What the 'New window' form sends: scope, start, end and reason.
  - `list_windows()` answers `GET /api/maintenance`: Reads data for the screen at this address.
  - `create_window()` answers `POST /api/maintenance`: Creates or runs data for the screen at this address.
- **`management.py`**: Management summary: incidents, changes, availability and repair time per app for the last 7 to 30 days.
  - `compute_management_summary()` (function): Works out one app's row on the Management summary (incidents, changes, MTTR, availability).
  - `get_management()` answers `GET /api/management`: Reads data for the screen at this address.
- **`metrics_explorer.py`**: Metrics explorer: metric-name suggestions and PromQL queries over a time range.
  - `metric_names()` answers `GET /api/metrics/names`: Reads data for the screen at this address.
  - `query_metrics()` answers `GET /api/metrics/query`: Reads data for the screen at this address.
- **`platform.py`**: Platform health: are SENTINEL's own stores up, how the background jobs are doing, and the collector list.
  - `get_collectors()` answers `GET /api/collectors`: Reads data for the screen at this address.
  - `get_platform()` answers `GET /api/platform`: Reads data for the screen at this address.
  - `get_doctor()` answers `GET /api/platform/doctor`: Reads data for the screen at this address.
- **`probes.py`**: Receives check results and SBOMs sent by the probe on each host.
  - `livez()` answers `GET /livez`: Reads data for the screen at this address.
  - `readyz()` answers `GET /readyz`: Reads data for the screen at this address.
- **`problems.py`**: Problems: open problems with root cause and evidence, and the confirm or reject verdict.
  - `VerdictBody` (class): A person's verdict on a problem: confirmed or rejected.
  - `list_problems()` answers `GET /api/problems`: Reads data for the screen at this address.
  - `set_verdict()` answers `POST /api/problems/{prob_id}/verdict`: Creates or runs data for the screen at this address.
  - `get_evidence()` answers `GET /api/problems/{prob_id}/evidence`: Reads data for the screen at this address.
  - `get_similar()` answers `GET /api/problems/{prob_id}/similar`: Past closed problems most like this one: same component or layer, matching alerts, similar symptoms.
- **`reports.py`**: Scheduled reports: schedules, recipients and previews.
  - `ScheduleItem` (class): One report schedule: kind, day, hour, minute and time zone.
  - `SchedulesUpdate` (class): The full list of schedules saved from the Scheduled reports screen.
  - `effective_report_schedules()` (function): Return saved report schedules when present, otherwise fall back to Settings.report_schedules.
  - `list_reports()` answers `GET /api/reports`: Reads data for the screen at this address.
  - `save_schedules()` answers `PUT /api/reports/schedules`: Replaces data for the screen at this address.
  - `preview_report()` answers `GET /api/reports/preview`: Reads data for the screen at this address.
- **`security.py`**: Security CVE & EOL API (GET /api/security).
  - `get_security_overview()` answers `GET /api/security`: Reads data for the screen at this address.
- **`settings.py`**: Settings saved from the UI (AI, ServiceNow, Jenkins) and the preflight check.
  - `get_settings()` answers `GET /api/settings`: Reads data for the screen at this address.
  - `update_settings()` answers `PUT /api/settings`: Replaces data for the screen at this address.
  - `preflight()` answers `POST /api/settings/preflight`: Creates or runs data for the screen at this address.
- **`slos.py`**: SLO screen: availability against the objective and how much error budget is left.
  - `list_slos()` answers `GET /api/slos`: Reads data for the screen at this address.
- **`status_page.py`**: The simple status page: up or down for every app.
  - `get_status_page()` answers `GET /api/status`: Reads data for the screen at this address.
- **`switches.py`**: API endpoints for inspecting and toggling SENTINEL switches.
  - `SwitchUpdate` (class): Turning a switch on or off, or pausing it until a time.
  - `get_switches_tree()` answers `GET /api/switches`: Reads data for the screen at this address.
  - `set_switch()` answers `PUT /api/switches/{kind}/{key:path}`: Replaces data for the screen at this address.
  - `get_ui_config()` answers `GET /api/ui-config`: Reads data for the screen at this address.
- **`topology.py`**: The dependency map used by the Impact screen.
  - `request_states()` (function): Component states for a web request, with switched-off components shown as disabled at once.
  - `get_topology()` answers `GET /api/topology`: Reads data for the screen at this address.
- **`versions.py`**: Versions and drift: what runs where, and what differs from its group or target.
  - `get_versions()` answers `GET /api/versions`: Reads data for the screen at this address.
- **`view_gate.py`**: Switching a view off on the Features page also closes the APIs behind it.
  - `views_for_path()` (function): Finds which views use the API at this address.
  - `view_gate()` (function): App-wide dependency: 403 when every view that uses this API is switched off.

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
  - `StagingFakeDirectory` (class): Local staging-only fake directory accepting 'dev' in sentinel-admins.
- **`roles.py`**: Roles (viewer, operator, manager, admin), the role check on each endpoint, and the CSRF check on every change.
  - `Role` (class): Access roles ordered from lowest to highest privilege.
  - `SessionUser` (class): Authenticated user extracted from the signed session cookie.
  - `role_for_groups()` (function): Return the highest mapped Role for the user's AD groups, or None.
  - `get_current_user()` (function): Extract and verify the signed session cookie, re-checking AD groups hourly.
  - `require_role()` (function): FastAPI dependency enforcing minimum role and CSRF on non-GET requests.
- **`session.py`**: Signs and reads the session cookie.
  - `sign_session()` (function): Sign a session payload using itsdangerous.
  - `verify_session()` (function): Verify and decode a signed session token, or return None if invalid/expired.
  - `new_csrf_token()` (function): Generate a random CSRF token.

#### `backend/sentinel/collect/`

Collection. Builds the configuration for the OpenTelemetry gateway and agents, runs the built-in pollers (URL, Avi, NAS, directory), runs custom checks and writes metrics.

- **`__init__.py`**: Marks this folder as a Python package.
- **`agent_config.py`**: Builds the configuration file for the agent on each host.
  - `UnknownHost` (class): Raised when no inventory component or node group lists the requested host.
  - `render_probe_config()` (function): Render probe.json for a host if its component or node group configures probe.
  - `render_agent_config()` (function): Render an OpenTelemetry Collector agent config for a given host.
- **`checks.py`**: Runs the custom Python checks and reads their JSON results.
  - `CheckResult` (class): Result of executing a custom Python health check.
  - `run_check()` (function): Execute a custom check script in a subprocess with timeout and JSON parsing.
- **`gateway_apply.py`**: Keep this VM's gateway config in step with the inventory and the admin switches.
  - `ApplyResult` (class): Whether a new gateway configuration was applied, and any error.
  - `apply_gateway_config()` (function): Writes the new gateway configuration, checks it, and restarts the gateway only if the check passes.
- **`gateway_config.py`**: Builds the OpenTelemetry gateway configuration from the inventory and the switches.
  - `render_gateway_config()` (function): Render the OpenTelemetry Collector gateway configuration.
- **`gateway_env.py`**: Secrets the gateway and VictoriaMetrics need, handed to the child process only.
  - `db_secret_name()` (function): Name of the secret that holds a database password for the gateway.
  - `db_env_key()` (function): Name of the environment variable the gateway reads that password from.
  - `gateway_secret_map()` (function): Environment variable name -> secret name, for every ${env:...} in gateway.yaml.
  - `resolve_env()` (function): Fetch each secret.
- **`k8s_values.py`**: Builds the Helm values for the collector in each Kubernetes cluster.
  - `render_k8s_values()` (function): Render Helm values for the OpenTelemetry daemonset and cluster-collector charts.
- **`redaction.py`**: Shared log redaction rules (feeds both gateway OTTL and AI redactor).
  - `RedactionRule` (class): One rule for hiding secrets in logs (a pattern and its replacement).
  - `load_redaction_rules()` (function): Reads the redaction rules from `config/redaction.yaml`.
  - `redact_text()` (function): Applies the redaction rules to a piece of text.
  - `check_re2_compatible()` (function): Raise ValueError if the pattern would be rejected by the collector's Go RE2 engine.
  - `ottl_redaction_statements()` (function): OTTL statements that mask every rule in the body and in string attributes.
- **`writer.py`**: Turns poll results into metric samples and writes them to VictoriaMetrics.
  - `reason_class()` (function): Map a free-text failure reason to a short, bounded label value.
  - `format_prometheus_text()` (function): Format samples into Prometheus text exposition format.
  - `MetricWriter` (class): Writes samples to every VictoriaMetrics node, never raising on node failure.

#### `backend/sentinel/collect/pollers/`

Small programs that ask one kind of system for its health: a URL, the Avi controller, a NAS filer, LDAP or SSO.

- **`__init__.py`**: Marks this folder as a Python package.
- **`avi.py`**: Asks the Avi controller for virtual service and pool health.
  - `AviController` (class): Client for VMware Avi Load Balancer REST API.
  - `poll_avi()` (function): Poll Avi virtual services matching the component.
- **`breaker.py`**: A circuit breaker: stops calling a system that keeps failing, then tries again later.
  - `BreakerOpen` (class): Raised when a circuit breaker is open.
  - `CircuitBreaker` (class): Per-target circuit breaker.
- **`directory.py`**: LDAP and SSO shared-layer pollers.
  - `check_ldap()` (function): Checks an LDAP server answers and a test bind works.
  - `check_sso()` (function): Checks the SSO sign-in page answers.
  - `check_oidc_token()` (function): Time a client-credentials token request.
  - `directory_alert_rules()` (function): Alert rules for the shared LDAP and SSO items that are in the inventory.
- **`nas.py`**: Asks the NAS filer for share health and space used.
  - `NasClient` (class): Protocol for querying NAS capacity and performance.
  - `SnmpNasClient` (class): SNMP HOST-RESOURCES-MIB NAS client.
  - `RestNasClient` (class): REST NAS client for vendor JSON capacity/latency endpoints.
  - `poll_nas()` (function): Poll NAS metrics for a component.
- **`registry.py`**: The list of built-in pollers.
  - `BreakerRegistry` (class): Shared registry of per-(kind, target) circuit breakers.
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
  - `correlate()` (function): Group connected alerts within 15 minutes into Problems with ranked root candidates.
- **`snapshot.py`**: Draws the small snapshot image attached to an incident.
  - `render_chart_png()` (function): Render a compact PNG chart snapshot using matplotlib Agg.
  - `incident_chart()` (function): The root component's status over the last hour, as a PNG for the ServiceNow incident.

#### `backend/sentinel/demo/`

Synthetic demo data, shown only when Demo mode is switched on and always labelled as demo data.

- **`__init__.py`**: Marks this folder as a Python package.
- **`data.py`**: The synthetic demo apps and issues.

#### `backend/sentinel/exceldash/`

- **`__init__.py`**: Marks this folder as a Python package.
- **`reader.py`**: Read and validate per-app Excel dashboard workbooks.
  - `Sheet` (class): One sheet of a workbook: its column names and rows.
  - `ChartSpec` (class): One chart defined on the `_charts` sheet: type, sheet, columns, sort and top-N.
  - `Workbook` (class): A whole workbook after reading: its sheets, charts and warnings.
  - `WorkbookError` (class): Raised when an Excel workbook cannot be read or exceeds safety limits.
  - `read_workbook()` (function): Parse an .xlsx workbook into normalized sheets, chart specs, and warnings.
- **`shape.py`**: Filter, sort, and shape parsed Excel sheet data into chart payloads.
  - `SortChoice` (class): The sort the user picked on the page: column, direction and top-N.
  - `build_chart()` (function): Shape a ChartSpec + Sheet into the JSON payload expected by the UI.
- **`store.py`**: Mtime-cached store of per-app Excel dashboard workbooks.
  - `Entry` (class): One app's workbook in the cache, with the file time it was read at.
  - `ExcelDashStore` (class): Scan a directory of `<app>.xlsx` files, caching by `(mtime_ns, size)`.

#### `backend/sentinel/health/`

Works out the status of every component (healthy, warning, critical, no data, maintenance, disabled) and rolls it up to the app.

- **`__init__.py`**: Marks this folder as a Python package.
- **`default_rules.py`**: Default thresholds used to decide warning and critical.
  - `ThresholdRule` (class): Default health rule for a component kind.
- **`evaluator.py`**: Works out each component's status from its latest metrics.
  - `evaluate()` (function): Evaluate component health states using default rules and write sentinel_component_status.
- **`groups.py`**: Node group health evaluation.
  - `GroupHealth` (class): Health summary for a single node group.
  - `evaluate_group_health()` (function): Compare discovered online count against expected_count.
- **`rollup.py`**: Rolls component statuses up into one status per app.
  - `ComponentState` (class): Current health state of a single component.
  - `AppHealth` (class): Aggregated health summary for an application.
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
- **`graph.py`**: The dependency graph: which components and shared items each app relies on.
  - `DependencyGraph` (class): Directed dependency graph over components and applications.
- **`hostsfile.py`**: Reads each app's Ansible-style hosts file (hosts/<app>.ini): [windows], [linux] and role groups that fill server lists in the app YAML.
  - `HostsFileError` (class): The hosts file has a line SENTINEL cannot read.
  - `HostsFile` (class): The parsed hosts file: its groups, host variables and each host's OS.
  - `expand_range()` (function): Expand one Ansible range such as ``web[01:03]`` (only the first range; nested ranges recurse).
  - `parse_hosts_ini()` (function): Parse an Ansible INI inventory.
  - `apply_hosts_file()` (function): Return a copy of ``app_file`` with hosts from the hosts file added to its components and node groups.
  - `uses_hosts_file()` (function): Ids of components and node groups that name groups with ``hosts_from``.
- **`loader.py`**: Loads the YAML files, checks them, and keeps the last good version if a file has an error.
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
  - `FixAction` (class): An allowed remediation action for an application.
  - `TargetVersion` (class): Expected version for a category and optional component role.
  - `LogRule` (class): Collector-side log filtering and sampling configuration.
  - `ApiField` (class): One value read from the app's own REST API (path is relative to the app URL).
  - `LicenceEndpoint` (class): Where in an app's API to read its licence.
  - `MembersEndpoint` (class): Where in an app's API to read the members of a node group.
  - `AppEndpoints` (class): API endpoints set in the app YAML.
  - `AppFile` (class): Top-level inventory definition for an application (v1 or v2).
- **`shared.py`**: The shape of `shared.yaml`: LDAP, SSO, shared Kubernetes clusters, Avi controllers, NAS filers.
  - `SharedItem` (class): Infrastructure item shared across multiple applications.
  - `SharedFile` (class): Top-level shared.yaml schema.

#### `backend/sentinel/itsm/`

ServiceNow: reads change requests and creates incidents.

- **`__init__.py`**: Marks this folder as a Python package.
- **`models.py`**: The ServiceNow record shapes SENTINEL uses.
  - `Change` (class): A ServiceNow change request.
  - `Incident` (class): A ServiceNow incident.
  - `RequestItem` (class): A ServiceNow request item.
  - `IncidentDraft` (class): An incident SENTINEL has written but not yet sent.
  - `ChangeRow` (class): Synced ServiceNow change requests.
  - `changes_between()` (function): Select the changes that touch the window [since, until].
  - `parse_snow_dt()` (function): Turns a ServiceNow date text into a proper date and time.
- **`servicenow.py`**: The ServiceNow client: read changes, create incidents.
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
- **`correlate_jobs.py`**: Correlation and ServiceNow jobs: problems, incident requests and change sync.
- **`estate_jobs.py`**: Estate jobs: node groups, agent fleet, host file changes, CVE scan, directory and gateway config.
- **`incidents.py`**: Sends approved incidents to ServiceNow.
  - `send_incident()` (function): Send an approved incident request to ServiceNow; queue with backoff if unavailable.
  - `send_pending_incidents()` (function): Retry approved incident requests waiting on ServiceNow.
- **`predict_jobs.py`**: Prediction jobs: baselines, anomalies, change points and log patterns.
- **`registry.py`**: Every background job, with its timer: pollers, alerts, correlation, reports, backups and more.
  - `builtin_alert_rules()` (function): Rules that come from packs, key signals, the built-in "app down" checks and shared LDAP/SSO.
  - `default_jobs()` (function): Return the standard worker job list.

#### `backend/sentinel/journeys/`

Synthetic user journeys: scripted steps such as log in, clone a repo, start a Jenkins build, upload and download a file.

- **`__init__.py`**: Marks this folder as a Python package.
- **`runner.py`**: Runs a journey step by step and records the result.
  - `JourneyRun` (class): The result of one run of a journey, step by step.
  - `run_journey()` (function): Execute a YAML-defined synthetic journey, marking remaining steps skipped on first failure.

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

#### `backend/sentinel/packs/`

One folder per vendor product (Jenkins, Bitbucket, Artifactory and so on). A pack knows how to call that product's API, which numbers matter (signals) and which built-in alert rules to use.

- **`base.py`**: The pack framework: how a pack is registered, how its rules are loaded, and the built-in 'API down' and 'URL down' rules every app gets.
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
  - `resolve_url_and_auth()` (function): Return (base_url, headers, basic_auth) from the app's url component.
  - `safe_poll()` (function): Execute pack poll with breaker and standardized error samples.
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
- **`signals.py`**: The key numbers (signals) for this product and their warning and critical levels.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/bitbucket/`

The **bitbucket** pack.

- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `BitbucketPack` (class): Atlassian Bitbucket Data Center app pack.
- **`signals.py`**: The key numbers (signals) for this product and their warning and critical levels.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/fortify/`

The **fortify** pack.

- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `FortifyPack` (class): Fortify Software Security Center app pack.
- **`signals.py`**: The key numbers (signals) for this product and their warning and critical levels.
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
- **`signals.py`**: The key numbers (signals) for this product and their warning and critical levels.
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

- **`controllers.py`**: Finds the controllers a CloudBees Operations Center manages, with their names and online status, from its API.
  - `Controller` (class): One controller found from the Operations Center: name, status and its own URL.
  - `discover_controllers()` (function): Controllers under the Operations Center at ``base``; [] for a plain Jenkins.
- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `JenkinsPack` (class): CloudBees Jenkins app pack.
- **`signals.py`**: The key numbers (signals) for this product and their warning and critical levels.
- **`tab.py`**: Data for the Jenkins 'Ops' tab on the app page (queue, executors, agents).
  - `fetch_jenkins_ops()` (function): Calls the Jenkins API with the API token and returns the Ops tab data.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/nexusiq/`

The **nexusiq** pack.

- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `NexusIqPack` (class): Sonatype Nexus IQ app pack.
- **`signals.py`**: The key numbers (signals) for this product and their warning and critical levels.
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
- **`signals.py`**: The key numbers (signals) for this product and their warning and critical levels.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/packs/teamcity/`

The **teamcity** pack.

- **`poller.py`**: Calls this product's API and turns the answers into metrics (health, version, licence, key numbers).
  - `TeamCityPack` (class): JetBrains TeamCity app pack.
- **`signals.py`**: The key numbers (signals) for this product and their warning and critical levels.
- **`logpatterns.yaml`**: Crucial log patterns for this product, shown on the app page and used by alert rules.
- **`rules.yaml`**: Extra built-in alert rules for this product (the 'API down' and 'URL down' rules come from `packs/base.py`).

#### `backend/sentinel/predict/`

Early warning: normal ranges (baselines), anomaly and change-point detection, and new log patterns.

- **`__init__.py`**: Marks this folder as a Python package.
- **`anomaly.py`**: Flags values outside their learned normal range.
  - `AnomalyAlert` (class): A value outside its normal range.
  - `AnomalyDetector` (class): Fires an anomaly alert when |robust z| >= 4 for 3 consecutive 5-min windows.
- **`baseline.py`**: Learns normal ranges and finds sudden level shifts (change points).
  - `NotEnoughHistory` (class): Raised when fewer than 14 days of history are available.
  - `Baseline` (class): Hour-of-week median and MAD baseline (168 buckets).
  - `fit_baseline()` (function): Learns the normal range of a metric for each hour of the week.
  - `score()` (function): Compute robust z-score against the hour-of-week baseline.
  - `change_points()` (function): Detect step shifts using two-sided CUSUM over normalized series.
- **`log_patterns.py`**: Groups log lines into patterns and spots new or growing ones.
  - `PatternFinding` (class): A new or suddenly frequent log pattern.
  - `PatternMiner` (class): Mines log templates per app using Drain3 and flags new or surging patterns.
- **`store.py`**: PostgreSQL storage for prediction results (baselines and log patterns).
  - `BaselineRow` (class): Hour-of-week baseline for one app signal (table from migration 0006).
  - `LogPatternRow` (class): Mined log template per app (table from migrations 0007 and 0011).
  - `baseline_id()` (function): Makes the id under which a baseline is saved.
  - `pattern_id()` (function): Makes the id under which a log pattern is saved.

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
- **`conjur.py`**: Fetches secrets from Conjur (for later).
  - `ConjurProvider` (class): CyberArk Conjur REST secret provider.
- **`cyberark_ccp.py`**: Fetches secrets from CyberArk CCP using a client certificate.
  - `CyberArkCcpProvider` (class): CyberArk Central Credential Provider over mutual TLS.
- **`env.py`**: Reads secrets from `SENTINEL_SECRET_...` environment variables (staging and tests only).
  - `EnvProvider` (class): Staging-only environment variable secret provider.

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
- **`logs.py`**: The ClickHouse client: search logs, count matches, facets and volume over time.
  - `LogQuery` (class): Parameters for searching otel_logs.
  - `LogLine` (class): A single log record returned from ClickHouse.
  - `LogStore` (class): Protocol for searching stored logs.
  - `build_where()` (function): The WHERE clause and parameters shared by search, volume and facets.
  - `build_search_sql()` (function): Build a parameterised ClickHouse SQL query against otel_logs.
  - `ClickHouseLogStore` (class): ClickHouse implementation of LogStore querying otel_logs with node failover.
- **`metrics.py`**: The VictoriaMetrics client: instant and range queries, metric names, and writing samples. It tries the next node if one fails.
  - `StoreUnavailable` (class): Raised when a metrics or log store cannot be reached or returns 5xx.
  - `Sample` (class): Single instant metric sample.
  - `Series` (class): Time series of metric samples.
  - `MetricsClient` (class): Read client for VictoriaMetrics PromQL HTTP API with node failover.
  - `victoria_auth()` (function): Basic-auth pair for VictoriaMetrics, or None when no password secret is set.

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
  - `dedupe_certs()` (function): Deduplicate certificates by SHA-256 fingerprint and flag SHA-1 or TLS 1.0/1.1.
- **`eol.yaml`**: Settings used by this folder.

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

### Tools (`backend/tools/`)

- **`loadgen.py`**: Sends fake load to test how much SENTINEL can handle.
- **`make_inventory.py`**: Creates inventory YAML files from a list of hosts.

### Backend tests (`backend/tests/`)

pytest tests. The folders mirror `backend/sentinel/`. Run them with `pytest -q`. Each folder tests the matching folder of `backend/sentinel/`.

| Folder | Test files | Tests |
|---|---|---|
| `backend/tests/` | 36 | 118 |
| `backend/tests/actions/` | 2 | 12 |
| `backend/tests/ai/` | 5 | 12 |
| `backend/tests/alerts/` | 2 | 11 |
| `backend/tests/api/` | 35 | 77 |
| `backend/tests/approvals/` | 2 | 5 |
| `backend/tests/auth/` | 2 | 11 |
| `backend/tests/collect/` | 11 | 51 |
| `backend/tests/connectors/` | 1 | 2 |
| `backend/tests/correlate/` | 2 | 6 |
| `backend/tests/e2e/` | 4 | 5 |
| `backend/tests/exceldash/` | 2 | 17 |
| `backend/tests/health/` | 2 | 12 |
| `backend/tests/history/` | 1 | 1 |
| `backend/tests/inventory/` | 6 | 27 |
| `backend/tests/itsm/` | 1 | 4 |
| `backend/tests/jobs/` | 6 | 32 |
| `backend/tests/journeys/` | 2 | 10 |
| `backend/tests/oncall/` | 1 | 2 |
| `backend/tests/packs/` | 10 | 34 |
| `backend/tests/perf/` | 1 | 2 |
| `backend/tests/predict/` | 3 | 6 |
| `backend/tests/reports/` | 1 | 5 |
| `backend/tests/stores/` | 2 | 7 |
| `backend/tests/versions/` | 1 | 3 |

## Probe (`probe/`)

A small Python program installed next to the OpenTelemetry agent on each server. It runs checks the agent cannot do and sends the results to the gateway.


#### `probe/sentinel_probe/`

The probe's code.

- **`__init__.py`**: SENTINEL lightweight host probe (Python stdlib only).
- **`__main__.py`**: Main entry point for sentinel-probe.
  - `run_with_timeout()` (function): Runs one check but gives up if it takes too long.
  - `run_once()` (function): Runs every check once and sends the results.
  - `upload_sbom()` (function): Sends the host's software list (SBOM) for CVE scanning.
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
- **`handles.py`**: Open file handles check.
  - `parse_file_nr()` (function): Reads how many file handles Linux has in use.
  - `check_handles()` (function): Warns when open file handles get close to the limit.
- **`localhost.py`**: Localhost HTTP health and latency check.
  - `check_localhost()` (function): Times the app on localhost and through the VIP, to tell an app problem from a network one.
- **`nas.py`**: NAS latency check (stat, list, read, bounded write+delete).
  - `check_nas()` (function): Times a small write and read on the NAS mount.
- **`ntp.py`**: NTP offset check using fixed argument lists without a subshell.
  - `check_ntp()` (function): Clock offset in ms.
- **`packages.py`**: Installed packages inventory -> CycloneDX 1.5 SBOM.
  - `collect_packages()` (function): Lists the installed packages on the host.
  - `build_cyclonedx_sbom()` (function): Turns the package list into a standard SBOM file.
- **`tcp.py`**: TCP connection state counts.
  - `parse_proc_net_tcp()` (function): Reads Linux's table of open TCP connections.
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

- **`client.ts`**: `apiFetch`: calls the backend with the session cookie and the CSRF token. Also exports: `getEnv`, `setEnv`, `initialEnv`.

#### `frontend/src/auth/`

The sign-in page and the code that remembers who is signed in.

- **`AuthGate.tsx`**: Shows the sign-in page until you are signed in, then the app.
- **`LoginPage.tsx`**: The sign-in page.
- **`useSession.ts`**: Remembers who is signed in and handles sign-out.

#### `frontend/src/shared/`

Building blocks used by many screens: tables, charts, status pills, empty and error messages, the loading hook.

- **`AiPanel.tsx`**: The 'AI suggestion / Explain' box.
- **`BarChart.tsx`**: Simple bar chart (vertical or horizontal) used by the App dashboards view.
- **`CapacityBar.tsx`**: A bar that shows how full something is.
- **`DataTable.tsx`**: The table used everywhere, with click-to-sort columns.
- **`Donut.tsx`**: A small ring chart.
- **`EmptyState.tsx`**: The grey message shown when a list is empty.
- **`EntityLink.tsx`**: A link to an app, component, host or database page. Also exports: `entityPath`.
- **`FixRequestButton.tsx`**: The 'Request' button for a fix action on a component or host page.
- **`ScopedChanges.tsx`**: The Changes tab for one app or host.
- **`ScopedLogs.tsx`**: The Logs tab for one app or host.
- **`StatTile.tsx`**: A tile with one big number and a label.
- **`StatusPill.tsx`**: The coloured status label (Healthy, Warning, Critical, No data, Maintenance, Disabled).
- **`TimeSeries.tsx`**: A line chart over time (uPlot).
- **`ViewFrame.tsx`**: The frame of every screen: title, buttons, error and 'store not answering' banners.
- **`appCounts.ts`**: The size counts read from each app's API (repositories, projects, controllers) and how they are written as text. Also exports: `countsText`.
- **`status.ts`**: Turns an up/down probe result into a status for the status label. Also exports: `upToStatus`.
- **`styles.ts`**: Shared styles: the input box style used in filter bars and forms, and the colour for each log level. Also exports: `inputStyle`, `LOG_LEVEL_COLOR`.
- **`useApi.ts`**: Loads data from one API address and tracks loading, error and degraded states.
- **`useFixRun.ts`**: Runs an approved fix and polls until it finishes.
- **`useTimeRange.ts`**: Reads the time range chosen in the header.

#### `frontend/src/shell/`

The frame around every screen: the header, the menu on the left, the clocks, the time-range picker.

- **`Clocks.tsx`**: The four clocks in the header (your regions' time zones). Also exports: `CLOCKS`, `formatClock`.
- **`EnvSwitch.tsx`**: Shows staging or production.
- **`Footer.tsx`**: The footer on every page: copyright years, company name and licence text.
- **`Header.tsx`**: The top bar.
- **`Layout.tsx`**: Puts the header, menu and screen together; folds the menu on small screens.
- **`Logo.tsx`**: The logo at the top left; hides itself if the image is missing.
- **`Sidebar.tsx`**: The menu on the left.
- **`TimeRange.tsx`**: The time-range picker.
- **`brand.ts`**: Your logo file, company name and licence text in one place: edit this to brand SENTINEL. Also exports: `BRAND`, `copyrightYears`.
- **`nav.ts`**: The menu: groups and items, in order. Also exports: `NAV`, `ALL_NAV_IDS`.

### Screens (`frontend/src/views/`)

Each folder is one screen (or a screen and its detail page). The `.test.tsx` files are unit tests for that screen.

| Folder | Screen | Files |
|---|---|---|
| `access-audit/` | Access & audit: who you are signed in as, and the audit log with filters. | `AccessAuditView.test.tsx`, `AccessAuditView.tsx` |
| `alert-rules/` | Alert rules: the built-in rules, your custom rules, and the form to add one. | `AlertRulesView.tsx` |
| `alerts/` | Alerts & on-call: open alerts and the on-call template download. | `AlertsView.test.tsx`, `AlertsView.tsx` |
| `approvals/` | Approvals: incident and fix-action requests waiting for an operator or manager. | `ApprovalsView.test.tsx`, `ApprovalsView.tsx` |
| `apps/` | Applications list and the app page (overview, components, logs, changes, ops tab, node groups). | `AppPage.test.tsx`, `AppPage.tsx`, `AppsList.tsx`, `JenkinsOps.tsx` |
| `ask/` | Ask SENTINEL: type a question, get an AI answer from the internal AI API. | `AskView.tsx` |
| `capacity/` | Capacity & runway: days until each disk or resource is full. | `CapacityView.test.tsx`, `CapacityView.tsx` |
| `changes/` | Changes: ServiceNow changes and host changes on one timeline. | `ChangesView.tsx` |
| `collectors/` | Collectors & agents: which hosts report and which agent version they run. | `CollectorsView.tsx` |
| `dashboards/` | Dashboards: your own pages of charts, stat tiles and tables. | `DashboardPage.tsx`, `DashboardsView.test.tsx`, `DashboardsView.tsx` |
| `databases/` | Databases list and database page (connections, cache hit, locks, slow queries, backups). | `DatabasePage.tsx`, `DatabasesView.tsx` |
| `demo/` | Demo mode: shows the synthetic demo data and the demo switch. | `DemoView.test.tsx`, `DemoView.tsx` |
| `excel-dashboards/` | App dashboards: charts from one Excel workbook per app, with sort and top-N, PROD/STG aware. | `ChartCard.tsx`, `ExcelDashboardsView.test.tsx`, `ExcelDashboardsView.tsx` |
| `fix-actions/` | Fix actions: the catalogue of one-click fixes, request one, run it after approval. | `FixActionsView.test.tsx`, `FixActionsView.tsx` |
| `health-checks/` | Health checks: every URL and custom check, and the journeys tab. | `HealthChecksView.tsx` |
| `home/` | Home: every application as a tile, totals and open problems. | `HomeView.test.tsx`, `HomeView.tsx`, `Topology.tsx`, `useHealth.ts` |
| `hosts/` | Hosts list and host page (CPU, disks, JVM, processes, logs, changes). | `HostPage.test.tsx`, `HostPage.tsx`, `HostsList.tsx` |
| `impact/` | Impact map: the dependency map with problem roots and apps at risk. | `ImpactView.tsx` |
| `incidents/` | Incidents: past and open problems with evidence and AI explanation. | `IncidentsView.test.tsx`, `IncidentsView.tsx`, `SimilarIncidents.test.tsx`, `SimilarIncidents.tsx` |
| `inventory/` | Inventory: the YAML and hosts files SENTINEL loaded, and the Reload now button. | `InventoryView.test.tsx`, `InventoryView.tsx` |
| `kubernetes/` | Kubernetes: clusters, then namespaces, workloads and pods. | `ClusterPage.tsx`, `KubernetesView.test.tsx`, `KubernetesView.tsx`, `NamespacePage.tsx`, `WorkloadPage.tsx` |
| `licences/` | Certificates & licences: what expires soon. | `LicencesView.test.tsx`, `LicencesView.tsx` |
| `logs/` | Logs: search, filters, facets and volume chart; create an alert from a search. | `LogsView.test.tsx`, `LogsView.tsx` |
| `maintenance/` | Maintenance windows: list and the New window form. | `MaintenanceView.test.tsx`, `MaintenanceView.tsx` |
| `management/` | Management summary: incidents, changes, availability and MTTR per app. | `ManagementView.tsx` |
| `metrics/` | Metrics explorer: PromQL query with name suggestions, chart or table, add to dashboard. | `MetricsView.test.tsx`, `MetricsView.tsx` |
| `network-edge/` | Network edge (Avi): virtual services, pool members, response time. | `NetworkEdgeView.test.tsx`, `NetworkEdgeView.tsx` |
| `platform-health/` | Platform health: SENTINEL's own stores, jobs, backups, collectors and the self-check. | `PlatformHealthView.tsx` |
| `problems/` | Problems: open problems with root cause, confidence and evidence. | `ProblemsView.tsx` |
| `reports/` | Scheduled reports: schedules, recipients and previews. | `ReportsView.test.tsx`, `ReportsView.tsx` |
| `security/` | Security & EOL: CVE findings and end-of-life components. | `SecurityView.tsx` |
| `settings/` | Settings: AI, ServiceNow and Jenkins addresses, and the preflight check. | `FeaturesView.test.tsx`, `FeaturesView.tsx`, `SettingsView.tsx` |
| `slos/` | SLOs: availability against target and error budget left. | `SlosView.tsx` |
| `status/` | Status page: a simple up/down list for every app. | `StatusView.tsx` |
| `storage/` | Storage (NAS): shares, space used, days until full, latency. | `StorageView.test.tsx`, `StorageView.tsx` |
| `versions/` | Versions & drift: versions by category, drift from group or target, config drift. | `VersionsView.test.tsx`, `VersionsView.tsx` |

### Browser tests (`frontend/e2e/`)

Playwright browser tests: they open the real app in Chromium and click through it.

- **`excel-dashboards.spec.ts`**: Browser test.
- **`features.spec.ts`**: Turning switches on and off and checking the screens follow.
- **`full.spec.ts`**: Opens every menu item and checks it loads without errors.
- **`phase1.spec.ts`**: Sign-in, home, apps and the first screens.
- **`prod-readonly.spec.ts`**: A read-only check that is safe to run against production after go-live.
- **`views-depth.spec.ts`**: Goes into detail pages: app, host, database, Kubernetes, incidents.

## Inventory, checks, config and versions


#### `inventory-example/`

Example inventory: one YAML file per application plus `shared.yaml`. Copy this folder, fill in your real hosts and URLs, and point `SENTINEL_INVENTORY_DIR` at it.

- **`inventory-example/shared.yaml`**: Shared infrastructure: LDAP, SSO, Kubernetes clusters, Avi controllers, NAS filers.
- **`inventory-example/apps/_TEMPLATE.yaml`**: A commented template for a new app file. Every field is explained.
- **`inventory-example/apps/aquasec.yaml`**: Example app file for **aquasec**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/argocd.yaml`**: Example app file for **argocd**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/argoworkflows.yaml`**: Example app file for **argoworkflows**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/artifactory.yaml`**: Example app file for **artifactory**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/auto-remediation.yaml`**: Example app file for **auto-remediation**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/bitbucket-ext.yaml`**: Example app file for **bitbucket-ext**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/bitbucket.yaml`**: Example app file for **bitbucket**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/code-review.yaml`**: Example app file for **code-review**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/fortify.yaml`**: Example app file for **fortify**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/github.yaml`**: Example app file for **github**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/jenkins.yaml`**: Example app file for **jenkins**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/mcp-server.yaml`**: Example app file for **mcp-server**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/nexusiq.yaml`**: Example app file for **nexusiq**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/otkr.yaml`**: Example app file for **otkr**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/performancecenter.yaml`**: Example app file for **performancecenter**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/sonarqube.yaml`**: Example app file for **sonarqube**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/apps/teamcity.yaml`**: Example app file for **teamcity**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/_TEMPLATE.ini`**: Example app file for **_TEMPLAT**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/aquasec.ini`**: Example app file for **aquase**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/argocd.ini`**: Example app file for **argoc**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/argoworkflows.ini`**: Example app file for **argoworkflow**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/artifactory.ini`**: Example app file for **artifactor**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/auto-remediation.ini`**: Example app file for **auto-remediatio**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/bitbucket-ext.ini`**: Example app file for **bitbucket-ex**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/bitbucket.ini`**: Example app file for **bitbucke**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/code-review.ini`**: Example app file for **code-revie**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/fortify.ini`**: Example app file for **fortif**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/github.ini`**: Example app file for **githu**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/jenkins.ini`**: Example app file for **jenkin**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/mcp-server.ini`**: Example app file for **mcp-serve**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/nexusiq.ini`**: Example app file for **nexusi**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/otkr.ini`**: Example app file for **otk**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/performancecenter.ini`**: Example app file for **performancecente**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/sonarqube.ini`**: Example app file for **sonarqub**: its components, node groups, signals, log patterns and fix actions.
- **`inventory-example/hosts/teamcity.ini`**: Example app file for **teamcit**: its components, node groups, signals, log patterns and fix actions.

#### `checks-example/`

Example custom check. Any Python file here that prints the standard JSON result becomes a check.

- **`checks-example/licence_expiry.py`**: Example custom check: opens a product's licence page and reports the days left.

#### `config/`

Configuration templates: the environment file, the list of secret names, and the log redaction rules.

- **`config/redaction.yaml`**: Patterns that hide passwords, tokens and keys in logs before they are stored.
- **`config/secrets.yaml`**: The names of the secrets and which CyberArk safe and object hold each one (no secret values).
- **`config/sentinel.env.example`**: Every setting with an example value. Copy it to `sentinel.env` and fill it in.

#### `versions/`

End-of-life dates for operating systems and products, used by the Security & EOL screen.

- **`versions/eol.yaml`**: End-of-life dates for OS and product versions.

## Deploy (`deploy/`)

Everything needed to install SENTINEL on the servers without internet access.


#### `deploy/`

Everything needed to install SENTINEL on the servers without internet access.

- **`PORTS.md`**: Every network connection SENTINEL needs (generated from `flows.py`); give it to the firewall team.
- **`README.md`**: How to build the offline bundle and install, upgrade or roll back.
- **`build-bundle.ps1`**: Builds the offline install bundle and checks every download's checksum.
- **`versions.json`**: Exact versions and checksums of the third-party programs in the bundle.

#### `deploy/agents/`

Rolling the agent out to the estate in waves: Ansible for Linux, PowerShell for Windows, with rollback.

- **`README.md`**: Instructions for this folder.

#### `deploy/agents/ansible/`

- **`.ansible-lint`**: Supporting file.
- **`inventory.example.ini`**: Supporting file.
- **`rollback.yml`**: Ansible playbook or settings for this step.
- **`site.yml`**: Ansible playbook or settings for this step.

#### `deploy/agents/ansible/roles/sentinel_agent/defaults/`

- **`main.yml`**: Ansible playbook or settings for this step.

#### `deploy/agents/ansible/roles/sentinel_agent/tasks/`

- **`main.yml`**: Ansible playbook or settings for this step.
- **`rollback.yml`**: Ansible playbook or settings for this step.

#### `deploy/agents/ansible/roles/sentinel_agent/templates/`

- **`sentinel-otelcol.service.j2`**: Supporting file.
- **`sentinel-probe.service.j2`**: Supporting file.

#### `deploy/agents/windows/`

- **`Install-SentinelAgent.ps1`**: PowerShell script for this step.
- **`Invoke-Wave.ps1`**: PowerShell script for this step.
- **`Uninstall-SentinelAgent.ps1`**: PowerShell script for this step.

#### `deploy/backup/`

Nightly backup scripts for PostgreSQL and VictoriaMetrics.

- **`backup-postgres.ps1`**: Nightly PostgreSQL backup to the NAS.
- **`backup-victoria.ps1`**: Nightly VictoriaMetrics backup to the NAS.

#### `deploy/clickhouse/`

Install script and configuration for the ClickHouse log servers on RHEL 9.

- **`backup.sh`**: Shell script for this step.
- **`clickhouse.env.example`**: Configuration template.
- **`install-rhel.sh`**: Installs and configures ClickHouse on a RHEL 9 server.
- **`keeper_config.xml.tmpl`**: Configuration template.

#### `deploy/clickhouse/config.d/`

- **`cluster.xml`**: Configuration template.
- **`cluster.xml.tmpl`**: Configuration template.
- **`keeper.xml`**: Configuration template.
- **`storage.xml`**: Configuration template.
- **`tls.xml`**: Configuration template.

#### `deploy/clickhouse/users.d/`

- **`sentinel.xml.tmpl`**: Configuration template.

#### `deploy/windows/`

Install, upgrade and uninstall scripts for the two Windows VMs, and the WinSW service definitions.

- **`install.ps1`**: Installs SENTINEL on a Windows VM as services.
- **`otelcol-gateway.xml`**: WinSW service definition for **otelcol-gateway** (how Windows starts and restarts it).
- **`sentinel-api.xml`**: WinSW service definition for **sentinel-api** (how Windows starts and restarts it).
- **`sentinel-worker.xml`**: WinSW service definition for **sentinel-worker** (how Windows starts and restarts it).
- **`sentinel.ps1`**: PowerShell script for this step.
- **`uninstall.ps1`**: Removes the services.
- **`upgrade.ps1`**: Upgrades in place, runs the smoke check, rolls back if it fails.
- **`victoriametrics.xml`**: WinSW service definition for **victoriametrics** (how Windows starts and restarts it).

#### `deploy/windows/tests/`

- **`install.Tests.ps1`**: PowerShell script for this step.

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
