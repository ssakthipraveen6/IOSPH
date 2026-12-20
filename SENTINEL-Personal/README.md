# SENTINEL

SENTINEL is an observability platform for the team that runs the company's developer tools. Its aim is to give one "god's view" of every application, server and piece of infrastructure the team owns.

- **Who uses it:** administrators, SREs and management. It is not a tool for developers.
- **What it covers:** about 15 applications used by roughly 3,000 teams:
  - CloudBees Jenkins, Bitbucket, JFrog Artifactory, TeamCity, Fortify, SonarQube, GitHub Enterprise, Nexus IQ and others
  - internal services such as the MCP server, the image builder and code review
- **Scale:** more than 1,000 servers, several Kubernetes clusters, Avi load balancers, databases and NAS shares.

What it does for you:

- **Sees everything in one place.** It shows health, key metrics and crucial logs for every app, component, host, database, Kubernetes cluster, Avi virtual service and NAS share.
- **Finds the real cause.** Many alerts are grouped into one *problem* with a likely root cause. A change made just before a problem is pointed out as the likely trigger.
- **Raises incidents safely.** It drafts two linked ServiceNow incidents: one for your team and one for the team that owns the component. They are only sent after an operator and a manager approve them.
- **Fixes common problems with one click.** It runs approved fix actions, such as a Jenkins job or a script on a host. Each one needs approval first, and each run is audited.
- **Warns before things break.** It forecasts capacity, watches certificate and licence expiry, spots version drift and CVEs, and uses baselines to flag anomalies.
- **Keeps data inside the network.** Logs never leave the company network. AI help (explanations and "Ask SENTINEL") uses only your internal AI API.
- **Every part can be switched off.** Any app, component, view, collector, job or alert rule can be turned off or paused from the Features page.

SENTINEL collects its own data with collectors that you install. Splunk, Dynatrace and OpenSearch belong to other teams, so SENTINEL only connects to them as optional extra sources.

---

## Tech stack

| Layer | Technology | Why |
|---|---|---|
| Web UI | React 18, TypeScript, Vite 8, React Router 7, uPlot charts | Fast single-page app; uPlot draws large time series cheaply |
| API | Python 3.12, FastAPI, Uvicorn, Pydantic 2 | Typed request and response models, automatic validation |
| Background worker | Python job runner (`backend/sentinel/worker.py`) | Polls, checks, alerting, correlation, reports, backups, daily audit export (`audit_export` 00:45 UTC) |
| App database | PostgreSQL 16, SQLAlchemy 2, Alembic migrations | Settings, alerts, problems, approvals, audit log, dashboards |
| Metrics store | VictoriaMetrics, two nodes (one per site) | Prometheus-compatible, small footprint, runs on Windows |
| Log store | ClickHouse, two RHEL 9 nodes plus Keeper | About 50 GB of logs a day, 30 days searchable; ClickHouse has no Windows build |
| Ingest gateway | OpenTelemetry Collector (contrib) | Receives OTLP and Avi syslog, removes secrets, writes to both stores |
| Host agents | OpenTelemetry Collector plus `probe/` (Python) | Host metrics and logs, plus extra checks: localhost vs VIP, TLS/cert store, TCP retrans, boot time, NAS latency, NTP, packages |
| Sign-in | AD/LDAP (ldap3); roles come from AD groups | viewer, operator, manager, admin |
| Secrets | CyberArk CCP now, Conjur later (`backend/sentinel/secrets/`) | No password is stored on disk or in config files |
| ITSM | ServiceNow REST API | Incidents and change requests |
| AI | Your internal OpenAI-compatible API (the `openai` client pointed at your URL) | Explanations and questions; only allow-listed hosts |
| Analytics | numpy, scikit-learn, drain3 | Baselines, anomaly and change-point detection, log pattern mining |
| Fix execution | Jenkins API, WinRM (pywinrm), SSH (paramiko) | One-click fix actions listed in the YAML files |
| Reports | Jinja2 HTML, openpyxl (Excel) | Weekly and monthly reports, on-call template |
| Tests | pytest, vitest with Testing Library, Playwright | Backend, frontend unit and browser tests |
| CI | Bitbucket Pipelines (`bitbucket-pipelines.yml`) | Runs every test against a real PostgreSQL and otelcol |
| Windows services | WinSW | Runs the API, worker, gateway and VictoriaMetrics as Windows services |

---

## Architecture

```
                     Users (browser)                 Managers / on-call (email, ServiceNow)
                           │ HTTPS                                   ▲
                           ▼                                         │
                    ┌──────────────┐                                 │
                    │   Avi VIP    │  (one name for both sites)      │
                    └──────┬───────┘                                 │
           ┌───────────────┴────────────────┐                        │
           ▼                                ▼                        │
 ┌─────────────────────┐          ┌─────────────────────┐            │
 │ Windows VM - site 1 │          │ Windows VM - site 2 │            │
 │  sentinel-api :8443 │          │  sentinel-api :8443 │            │
 │  sentinel-worker    │          │  sentinel-worker    │────────────┘
 │  otelcol gateway    │          │  otelcol gateway    │  ServiceNow, SMTP,
 │   OTLP :4318        │          │   OTLP :4318        │  Jenkins, WinRM/SSH,
 │   syslog :5514      │          │   syslog :5514      │  internal AI API
 │  VictoriaMetrics    │◄────────►│  VictoriaMetrics    │
 └─────────┬───────────┘  both    └─────────┬───────────┘
           │              written           │
           ▼                                ▼
 ┌─────────────────────┐          ┌─────────────────────┐     ┌───────────────────┐
 │ RHEL 9 - ClickHouse │◄────────►│ RHEL 9 - ClickHouse │◄───►│ ClickHouse Keeper │
 │  logs, replica 1    │          │  logs, replica 2    │     │  (small VM)       │
 └─────────────────────┘          └─────────────────────┘     └───────────────────┘

   PostgreSQL 16 (already ordered): SENTINEL's own state, shared by both sites
   NAS: nightly backups and the long-term log archive (Parquet files)

 ┌────────────────────────────────────────────────────────────────────────────┐
 │ Monitored estate: 1000+ servers (otelcol agent + probe), Kubernetes        │
 │ (one collector per cluster), Avi controllers (REST), NAS filers            │
 │ (REST/SNMP), databases (read-only users), app URLs and app APIs (packs),   │
 │ custom checks and browser journeys                                         │
 └────────────────────────────────────────────────────────────────────────────┘
```

### How data flows

1. **Collection.**
   - Agents on hosts and Kubernetes send metrics and logs over OTLP to the gateway on port 4318. Avi sends request logs as syslog to port 5514.
   - The worker also pulls data itself:
     - URL checks and app APIs (one *pack* per vendor product, in `backend/sentinel/packs/`)
     - Avi and NAS REST APIs, directories (LDAP and SSO) and databases
     - custom Python checks (`<inventory>/checks/<component id>.py`) and browser journeys
2. **Storage.**
   - The gateway removes secrets from logs (`config/redaction.yaml`).
   - It writes metrics to both VictoriaMetrics nodes and logs to ClickHouse.
   - SENTINEL's own state is kept in PostgreSQL.
3. **Evaluation.** Every minute the worker:
   - works out each component's status (healthy, warning, critical, no data, maintenance, disabled)
   - checks the built-in and custom alert rules
   - groups open alerts into problems (`backend/sentinel/correlate/`)
   - links recent ServiceNow changes to those problems
4. **Action.**
   - A problem becomes an incident request, which waits on the Approvals page.
   - When both an operator and a manager approve, the worker creates the two linked ServiceNow incidents.
   - Fix actions follow the same approval path, then run through Jenkins, WinRM or SSH.
   - Maintenance windows stop paging for the components they cover.
5. **Display.**
   - The React UI calls the FastAPI `/api/...` endpoints, backed by React Query (`staleTime: 60s`, `sessionStorage` persistence, idle prefetching) and server-side `@cached_view` caching.
   - When the API is unreachable (`502+`), `AuthGate` renders `ServiceUnavailablePage` (with static fallback `frontend/public/unavailable.html` for Avi/IIS).
   - Includes `STG_DEMO` sample data mode (`SENTINEL_DEMO_ENV=true`), `Data readiness`, optional phase-2 distributed tracing, and ChatOps (`POST /api/chatops/callback`).
   - In production the API also serves the built UI from `frontend/dist`.

### Inventory is code

Each application has one YAML file. The files cover:
- its components: servers, databases, Avi virtual service, URL, NAS share, Kubernetes cluster, custom checks
- node groups with expected counts
- key signals and crucial log patterns
- fix actions, owners and target versions

Long server lists live next to it in `hosts/<app>.ini`, an Ansible-style file with `[windows]`, `[linux]` and role groups that the app YAML picks with `hosts_from`.

Shared infrastructure lives in `shared.yaml`: LDAP, SSO, shared Kubernetes clusters, Avi controllers and NAS filers.

The team keeps these files in Git and reviews changes through pull requests. SENTINEL reloads them every minute, or when you click **Reload now** on the Inventory page. See `inventory/` (`fixtures/inventory-example/`) and `docs/guides/inventory.md`.

### High availability

- Both Windows VMs run the full stack, and the VMs are on stretched infrastructure, so if a site fails its VM moves to the other site.
- Metrics are written to both VictoriaMetrics nodes, and ClickHouse keeps two replicas.
- The API and worker try the next store node when one does not answer.
- Pages say "store not answering" instead of showing wrong numbers.

---

## Repository layout

| Folder | What is in it |
|---|---|
| `backend/` | Python API, worker, tests and database migrations |
| `frontend/` | React web UI, unit tests and Playwright browser tests |
| `probe/` | Small Python add-on to the host agent for checks the collector cannot do |
| `inventory/` | Your inventory: app YAML files, `shared.yaml`, `hosts/` (Ansible-style server lists per app), Excel dashboards and `versions/` (end-of-life dates for the Security & EOL view) |
| `fixtures/` | Examples and demo data: `inventory-example/` (17 example apps), `inventory-demo/`, `excel-dashboards-example/`, `excel-dashboards-demo/`, `demo/` |
| `config/` | `sentinel.env.example`, secret names, log redaction rules, `excel-visible-columns.txt`, `excel-charts.yaml` (external chart definitions for `.xlsx`/`.csv` including `donut`) |
| `scripts/` | `remove-demo.py` (dry-run / `--apply` cleanup for demo data and the UI `DEMO` button) |
| `infra/` | `deploy/` (offline Windows bundle, versions, ports list, backups) and `pre-req/` (Windows services, agent rollout with Ansible and PowerShell, ClickHouse, PostgreSQL, certificates, ChatOps) |
| `docs/` | `rollout/` (runbook, go-live checklist and tasks), `guides/`, `architecture/`, `validation/` |

A plain-language guide to every folder, file and function is in **[Details.md](docs/architecture/Details.md)** (see [docs/README.md](docs/README.md) for all doc folders).

---

## Run it locally (development)

You need Python 3.12, Node 22 (22.13 or later) or Node 24, and PostgreSQL 16. SQLite also works for a quick look.

```powershell
# Back end
cd backend
python -m venv .venv
.venv\Scripts\pip install -e .[dev]
copy ..\config\sentinel.env.example sentinel.env    # then edit it
.venv\Scripts\alembic upgrade head
.venv\Scripts\sentinel-launch --env sentinel.env all --port 8000   # API and worker together; Ctrl+C stops both

# Front end
cd frontend
npm ci
npm run dev          # http://localhost:5173; /api calls go to port 8000
```

For a quick staging-style run:
- set `SENTINEL_ENVIRONMENT=staging`, `SENTINEL_DIRECTORY=fake` and `SENTINEL_SECRET_PROVIDER=env`, then sign in as `dev` / `dev`
- put any secret the code asks for in an environment variable named `SENTINEL_SECRET_<NAME>`, for example `SENTINEL_SECRET_VICTORIA_PASSWORD`
- never use these settings in production; the startup checks refuse them when `SENTINEL_ENVIRONMENT=prod`

## Tests

```powershell
cd backend;  .venv\Scripts\pytest -q         # set SENTINEL_TEST_PG and OTELCOL_BIN to run the full set
cd frontend; npx tsc --noEmit -p .; npx vitest run
cd frontend; npx playwright test --trace off  # starts its own API and dev server
```

`bitbucket-pipelines.yml` runs all of these in CI. Any skipped test fails the build.

## Deploy

- **Production install and upgrade:** `infra/deploy/README.md`, [docs/rollout/RUNBOOK.md](docs/rollout/RUNBOOK.md), [docs/rollout/production-readiness-map.md](docs/rollout/production-readiness-map.md), [docs/rollout/easy-win-prod-stg-guide.md](docs/rollout/easy-win-prod-stg-guide.md), [docs/architecture/views-and-files-map.md](docs/architecture/views-and-files-map.md), [docs/rollout/cli-debug-guide.md](docs/rollout/cli-debug-guide.md), and `infra/pre-req/`.
- **Steps still left before go-live:** [docs/rollout/go-live-checklist.md](docs/rollout/go-live-checklist.md).
- **Latest remaining-plan progress (migrations through `0031_alert_noise`, `sentinel paths --export`, `ai-usage`, alert noise/precision, audit diffs):** [docs/validation/remaining-plan-progress.md](docs/validation/remaining-plan-progress.md).

<!-- claude-docs-sync-1220 -->
## Status (20 Dec 2026)

- What changed on 20 Dec: [docs/changes-2026-12-20.md](docs/changes-2026-12-20.md); test record: [docs/validation/ship-round-1220.md](docs/validation/ship-round-1220.md).
- Work still open (Antigravity): [docs/architecture/implementation-plan-final-remaining.md](docs/architecture/implementation-plan-final-remaining.md).
- File-by-file reference regenerated: [docs/architecture/Details.md](docs/architecture/Details.md).
