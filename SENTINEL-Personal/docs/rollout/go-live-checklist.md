# SENTINEL go-live checklist: staging, then production

> **For the people doing the install, and for any coding agent picking up a Code task:** code tasks (marked **Code**) follow the usual rules: test first, **never push**. Install tasks (marked **Ops**) are done by the team on the servers and are ticked off in the checklist at the end.

**Goal:** SENTINEL runs in staging for two weeks without surprises, then goes live in production. After this plan:
- every `FILL-...` value in `config/sentinel.env` and every example host in the inventory is replaced with a real one
- every secret is read from CyberArk CCP, none from a file or an environment variable
- every network flow in the ports list for your inventory (`sentinel.cli ports`, saved as `PORTS-stg.md` / `PORTS-prod.md`) is open and `sentinel.cli doctor` passes on both VMs
- ClickHouse, AI, ServiceNow and LDAP, which could not be tested in the cloud validation, are tested for real in staging
- backups are restored once on purpose, and the restore is timed
- the Playwright browser suite and the read-only production check pass

**Why this plan exists:** the UI validation on 2026-11-30 passed every screen that does not depend on outside systems (backend 396 tests, frontend 59 tests, 44 pages with no console errors). The rest can only be proven on your network. The report is linked in the thread "Build and review the SENTINEL platform".

**What is already in the code and must be used, not rebuilt:**

| Need | Already there |
|---|---|
| List what is still to fill in | `python -m sentinel.cli setup-check` |
| Test every network connection | `python -m sentinel.cli doctor` and the Self-check button on Platform health |
| Quick end-to-end check after install or upgrade | `python -m sentinel.cli smoke --url https://<sentinel-url>` |
| Check the inventory files | `python -m sentinel.cli inventory check <dir>` |
| Plan agent waves and render host configs | `python -m sentinel.cli agents waves` / `agents render` |
| Ports for the firewall team | `python -m sentinel.cli ports` with your settings and inventory (`infra/deploy/PORTS.md` is the list for the example inventory; a test keeps it current); `sentinel.cli paths --export <file.csv>` exports connectivity paths for firewall requests |
| Remove demo data & UI button | `python scripts/remove-demo.py` (dry-run), then `--apply` once STG/PROD is live |
| Offline bundle with checksums | `infra/deploy/build-bundle.ps1` and `infra/deploy/versions.json` |
| Windows install, upgrade with rollback | `infra/pre-req/01-windows-services/install.ps1`, `upgrade.ps1` (`pre-req/...` inside bundle) |
| ClickHouse on RHEL 9 | `infra/pre-req/03-clickhouse-rhel/install-rhel.sh` |
| Agent rollout | `infra/pre-req/02-agent-and-probe/` (Ansible for Linux, PowerShell for Windows) |
| Backups | `infra/deploy/backup/` and `python -m sentinel.cli backup` |
| Startup safety | `setup_check.py` refuses `SENTINEL_DIRECTORY=fake` and `SENTINEL_SECRET_PROVIDER=env` when `SENTINEL_ENVIRONMENT=prod` |

## Global Constraints

- All earlier Global Constraints apply: truthfulness, no secret on disk, verified TLS, switches respected.
- **Log data never leaves the network.** The only AI host is your internal AI API, listed in `SENTINEL_AI_ALLOWED_HOSTS`.
- **Secrets:** CyberArk CCP now (`SENTINEL_SECRET_PROVIDER=ccp`), Conjur later. `env` is allowed only in staging, and only until Task 3 is done.
- **Staging first.** No step is done in production before it has passed in staging.
- **No change to production** without a ServiceNow change request, as for any other system your team runs.

---

## Phase A: Prepare (staging and production)

### Task 1 (Ops): Order what is still missing

- [ ] Confirm the servers: 2 Windows VMs (one per site), 2 RHEL 9 VMs for ClickHouse (8 vCPU, 32 GB, 1 TB each), 1 small RHEL VM for ClickHouse Keeper (2 vCPU, 4 GB). One set for staging (can be smaller), one for production.
- [ ] Confirm PostgreSQL 16 (already ordered): one database `sentinel` per environment, user `sentinel`, TLS on (`sslmode=verify-full`).
- [ ] Confirm the Avi VIP and DNS name (already ordered), one per environment, for the UI on port 8443 and the ingest VIP on port 4318.
- [ ] Confirm the NAS share for backups and the log archive.
- [ ] TLS certificates from your company CA for: the SENTINEL URL, the ingest VIP, both Windows VMs, both ClickHouse nodes. Put the CA chain in `corp-ca.pem`.
- [ ] Raise the firewall request from the ports list for your settings and inventory (from `backend\` with `SENTINEL_INVENTORY_DIR=..\inventory` and `SENTINEL_CONFIG_FILE=..\config\sentinel.env`): `python -m sentinel.cli ports | Out-File -Encoding utf8 ..\infra\deploy\PORTS-stg.md` (then `PORTS-prod.md` with the production settings). Use `Out-File`: `>` in Windows PowerShell 5.1 writes UTF-16. Do not overwrite `infra/deploy/PORTS.md`: a test compares it with the example inventory. Apps and components switched off with `enabled: false` are left out; custom check scripts and Jenkins controllers found at run time are not, so add their hosts by hand.

### Task 2 (Ops): Create the AD groups and service accounts

- [ ] AD groups: `sentinel-viewers`, `sentinel-operators`, `sentinel-managers`, `sentinel-admins` (or your own names; set them in `SENTINEL_GROUP_ROLES`).
- [ ] Put the operator and manager approvers in different groups. The approval rules need two different people.
- [ ] A read-only LDAP bind account for the LDAP health check (`ldap-monitor-password`).
- [ ] Service accounts with read-only access for each app API (Jenkins, Bitbucket, Artifactory and the rest), for Avi, for the NAS filers and for each monitored database.
- [ ] A Jenkins account that can start only the fix-action jobs listed in the YAML files.
- [ ] A ServiceNow integration user that can read change requests and create incidents.
- [ ] Optional SSO: register SENTINEL at the identity provider as a web app. Redirect URI `<SENTINEL URL>/api/auth/sso/callback`, scopes `openid profile email`, and a `groups` claim that sends the SENTINEL AD group names (ADFS: "Send Group Membership as a Claim" / Entra ID: group claims as sAMAccountName, filtered to the SENTINEL groups). Put the client secret in CyberArk as `sso-client-secret`.
- [ ] Optional open issues: a Jira token with browse rights on each app's project (`jira-token`) and a GitHub token with read access to each app's repositories' issues (`github-issues-token`).
- [ ] Optional rota sync: a wiki token that can download the on-call workbook (`rota-token`).

### Task 3 (Ops): Put every secret in CyberArk

- [ ] Create the CyberArk application ID and safe for SENTINEL (staging and production apart).
- [ ] Create one object for each name in `config/secrets.yaml`. Fix the `app_id` and `safe` there if yours differ. On the servers the file is `C:\sentinel\config\secrets.yaml`: `install.ps1` copies it there on the first install and never overwrites it, so later changes go into that copy.
- [ ] Issue the CCP client certificate for each Windows VM, and the agent certificate for the hosts (`SENTINEL_AGENT_CCP_APP_ID`, `SENTINEL_AGENT_CCP_SAFE`).
- [ ] Set `SENTINEL_SECRET_PROVIDER=ccp` in staging and production.
- **Done when:** `python -m sentinel.cli setup-check` shows no missing secret, and no `SENTINEL_SECRET_...` variable is set on any VM.

### Task 4 (Ops): Fill in the configuration

- [ ] Copy `config/sentinel.env.example` to `C:\sentinel\config\sentinel.env` on each VM.
- [ ] Replace every `FILL-...` value: URL, Avi Service Engine IPs, NAS path, PostgreSQL host, both VictoriaMetrics nodes, both ClickHouse nodes, ingest VIP, CCP host and IDs, AD host and base DN, ServiceNow instance and assignment group, Avi controller, SMTP relay and sender, NTP server.
- [ ] Set `SENTINEL_SITE=site1` on VM 1 and `site2` on VM 2. Everything else is the same.
- [ ] Set `SENTINEL_AI_BASE_URL` to your internal AI API and put its host name in `SENTINEL_AI_ALLOWED_HOSTS`. Leave them empty to run without AI; the screens then say AI is not set up.
- [ ] Fill `SENTINEL_MANAGER_EMAILS` (emergency overrides go here) and `SENTINEL_REPORT_RECIPIENTS`.
- [ ] Optional: `SENTINEL_SSO_ENABLED=true` with `SENTINEL_SSO_ISSUER` and `SENTINEL_SSO_CLIENT_ID`; `SENTINEL_JIRA_URL` / `SENTINEL_GITHUB_API_URL` for Open issues; `SENTINEL_ROTA_URL` for the rota on the wiki. Leave them empty to keep each one off.
- [ ] Use `SENTINEL_ENVIRONMENT=staging` in staging and `prod` in production.
- **Done when:** `python -m sentinel.cli setup-check` prints no gap.

### Task 5 (Ops): Write the real inventory

- [ ] Edit `inventory/` directly (or copy `fixtures/inventory-example/` into your inventory Git repository). Keep `_TEMPLATE.yaml` and `hosts/_TEMPLATE.ini` as the guides.
- [ ] Every app already has its full set of parts with placeholders: `apps/<app>.yaml` (URL, staging URL, Avi VIP, database, NAS share, node groups) and `hosts/<app>.ini` (servers under `[windows]`/`[linux]` and role groups). Replace each `*.example.internal` and `FILL` value; `setup-check` lists the ones left.
- [ ] For each app: real hosts by node group with expected counts, databases, Avi virtual service, URL, NAS share, Kubernetes cluster, owner team and ServiceNow assignment group, target versions, fix actions (Jenkins job names).
- [ ] Fill `shared.yaml`: LDAP, SSO, shared Kubernetes clusters, Avi controllers, NAS filers.
- [ ] Remove example apps you do not run, or switch them off on the Features page.
- [ ] Add a pull-request check in the inventory repository: `python -m sentinel.cli inventory check apps/`.
- [ ] Set `expected_count` on the Kubernetes node groups (pods, controllers, enforcers) to their replica counts.
- [ ] Optional, per app: golden `journeys:` (synthetic sign-in / build / upload checks with a test account), `issues:` (Jira project, GitHub repos) and `dynatrace: management_zones`. See `docs/guides/inventory.md`.
- [ ] NAS shares: set `SENTINEL_NAS_REST_URL`, or `protocol: snmp` with `filer_host` and the community secret on each share.
- [ ] Add every app secret listed at the end of `config/secrets.yaml` to CyberArk (API tokens and read-only database logins).
- **Done when:** `inventory check` passes, `setup-check` shows no inventory placeholder, and the Inventory page shows every file with no error.

---

## Phase B: Install staging

### Task 6 (Ops): Build the offline bundle

- [ ] On a build machine with internet, run `infra/deploy/build-bundle.ps1`.
- [ ] Before the first production build, compare each value in `infra/deploy/versions.json` → `sha256` once with the checksums published by each project (otelcol-contrib, VictoriaMetrics, vmutils, WinSW). The values in the file were taken from the downloads on 2026-11-29.
- [ ] Keep the bundle and its checksum with your release records.

### Task 7 (Ops): ClickHouse on RHEL 9

- [ ] Run `infra/pre-req/03-clickhouse-rhel/install-rhel.sh` on both nodes and on the Keeper VM, with `clickhouse.env` filled from `clickhouse.env.example`.
- [ ] Check that both replicas see each other and that the `otel_logs` table exists on the `sentinel` cluster. Flows: both nodes to Keeper on 9281 (TLS), and node to node on 9009 (replicas copy data parts); both are in the ports list.
- [ ] Check TLS on port 8443 with the company CA.
- [ ] Check the users: the gateway writes with `clickhouse-write-password`, the API reads with `clickhouse-password`.

### Task 8 (Ops): SENTINEL on both Windows VMs

- [ ] Unpack the offline bundle on each Windows VM and run `.\pre-req\01-windows-services\install.ps1` (source: `infra/pre-req/01-windows-services/install.ps1`) on VM 1, then VM 2. It installs the API, the worker, the otelcol gateway and VictoriaMetrics as Windows services.
- [ ] Run the database migrations once (`install.ps1` does it). By hand: `..\venv\Scripts\python.exe -m alembic upgrade head` from `C:\sentinel\current\backend` (current head includes `0030_alerts_open_component` and `0031_alert_noise`). It reads `C:\sentinel\config\sentinel.env` by itself (or the file in `SENTINEL_CONFIG_FILE`) and the database password from CyberArk, like the services.
- [ ] Point the Avi pool for the UI at both VMs on 8443, with unauthenticated health check `GET /livez` (never `/api/health`, which requires login and returns `401`). Use TCP monitor `4318` for the ingest VIP. Raise the Avi (or IIS) request body limit to at least `SENTINEL_EXCEL_MAX_UPLOAD_MB` (default `500` MB) and idle timeout to at least `300 s` for `/api/excel-dashboards/upload`.
- [ ] Run `python -m sentinel.cli doctor` on each VM.
- **Done when:** `doctor` is green on both VMs and `smoke --url https://<staging-url>` passes.

### Task 9 (Ops): First agents in staging

- [ ] Plan waves: `python -m sentinel.cli agents waves --app <app>` (e.g. `--app jenkins`). Start with 5 to 10 hosts from one app.
- [ ] Render configs (`agents render`) and roll out with `infra/pre-req/02-agent-and-probe/ansible` (Linux) or `infra/pre-req/02-agent-and-probe/windows` (Windows) (inside the unpacked bundle, `agents/`).
- [ ] Install the Kubernetes collectors per staging cluster: `sentinel agents render-k8s --app <app> --out <dir>`, create the ingest-token Secret, then the two `helm upgrade --install` commands (`infra/pre-req/02-agent-and-probe/README.md`, section 5).
- [ ] Point Avi syslog at the gateway on port 5514.
- **Done when:** Collectors & agents shows every host in the wave as reporting, and Logs shows lines from them.
- [ ] Open **Data readiness** (or run `sentinel readiness --fetch`). Every source should be `ok` or a deliberate `off`. Work through each `not configured`, `secret missing`, `no data` and `stale` row with its "Fix" text before moving on.

---

## Phase C: Prove staging

### Task 10 (Ops): Test what the cloud validation could not

Each item is a test on the real system. Write the result in the checklist at the end.

- [ ] **ClickHouse logs:** search, facets, volume chart, "Create alert from search", a log-pattern rule that fires, the Logs tab on an app and a host.
- [ ] **Log redaction:** send a test line with a fake password and token; check the stored line shows the redaction mark instead.
- [ ] **LDAP sign-in:** one user from each of the four groups signs in and sees only what their role allows. A user in no group is refused.
- [ ] **ServiceNow:** changes appear on the Changes page and in correlation. Approve one test incident (operator, then a different manager) and check exactly two linked incidents are created, once.
- [ ] **Emergency override:** check the managers get the email.
- [ ] **Fix action:** request, approve and run one harmless Jenkins job; check its output and the audit entry. Try one WinRM and one SSH action on a test host.
- [ ] **AI:** Explain on a problem, and Ask SENTINEL. Check in the AI API's logs that no raw secret or personal data was sent.
- [ ] **Maintenance window:** open one on a component, make it fail, check no page is sent and the status shows Maintenance.
- [ ] **Reports:** a weekly and a monthly schedule send email on the right day.
- [ ] **Failover:** stop VM 1's services; the UI keeps working through the VIP, metrics are still there, the worker on VM 2 runs the jobs. Start VM 1 again.
- [ ] **Store down:** stop one ClickHouse node and one VictoriaMetrics node in turn; pages keep working or say "store not answering", never wrong numbers.

### Task 11 (Ops): Backup and restore drill

- [ ] Check the nightly PostgreSQL and VictoriaMetrics backups land on the NAS (`infra/deploy/backup/`), and Platform health shows them as recent.
- [ ] Restore PostgreSQL into an empty staging database and start SENTINEL against it. Time it.
- [ ] Restore one VictoriaMetrics backup with `vmrestore`. Time it.
- [ ] Check the log archive job writes Parquet files to the NAS after 30 days (or run it once by hand).
- [ ] Write the restore steps and times into `docs/rollout/RUNBOOK.md`.

### Task 12 (Code): Run the full browser suite against staging data

- [ ] Run `npx playwright test --trace off` in CI (Bitbucket Pipelines) and on a staging copy. It was not run in the cloud validation because of a port clash.
- [ ] Fix any failure as a normal task. Do not skip or weaken a test.
- [ ] After go-live, run `prod-readonly.spec.ts` against production; it only reads.

### Task 13 (Code): Close the small gaps left by the validation

- [x] Scheduled reports: refuse a second schedule with the same kind, day, hour, minute and time zone (`409` from `PUT /api/reports/schedules`, surfaced in `ReportsView`). Tested.
- [x] Dashboards: refuse a second dashboard with the same title for the same owner (`409` from `POST`/`PUT /api/dashboards`). Tested.
- [ ] Add an integration test for the log facets and volume API against a real ClickHouse in CI (a ClickHouse container next to the PostgreSQL one in `bitbucket-pipelines.yml`).
- [ ] Commit locally, one commit per item.

### Task 14 (Ops): Load and soak

- [ ] Roll the agents out to all staging hosts in waves.
- [ ] Run `backend/tools/loadgen.py` to bring the load near production: about 50 GB of logs a day and the metrics of 1,000 hosts.
- [ ] Watch for two weeks: Platform health (jobs late or failing), disk use on ClickHouse and VictoriaMetrics, API response time, worker memory.
- [ ] Tune alert thresholds where they are noisy. Every change goes through the inventory Git repository.
- **Done when:** two weeks with no unexplained job failure, no data gap, and a page load under 2 seconds on Home, Apps and Logs.

---

## Phase D: Production go-live

### Task 15 (Ops): Install production

- [ ] Repeat Tasks 6 to 8 with the production servers, secrets and configuration. Use the same bundle that passed staging.
- [ ] `setup-check` shows no gap, `doctor` is green on both VMs, `smoke` passes.
- [ ] Startup refuses `SENTINEL_DIRECTORY=fake` and `SENTINEL_SECRET_PROVIDER=env`; check this once on purpose, then put the right values back.

### Task 16 (Ops): Roll the agents out in production

- [ ] Wave 1: 10 hosts from one app. Wait one day.
- [ ] Wave 2: 10% of hosts. Wait one day.
- [ ] Then the rest in waves of about 200 hosts. Roll a wave back with the scripts in `infra/pre-req/02-agent-and-probe/` if CPU or memory on the hosts goes up more than expected.
- [ ] Kubernetes collectors per cluster, then Avi syslog.

### Task 17 (Ops): Go-live checklist

- [ ] Inventory: all 15 apps loaded, example apps removed or switched off.
- [ ] Demo mode switched off (`SENTINEL_DEMO_ENV=false` in prod; see [production-readiness-map.md](production-readiness-map.md) for line-by-line settings).
- [ ] Multi-env `request_scope` verified on `infra_catalog` and `infra_console_overview` in staging before prod rollout.
- [ ] `sentinel readiness --markdown` attached to the go-live record: no source left `not_configured` or `secret_missing` except ones switched off on purpose (tracing stays off until phase 2).
- [ ] Alert rules and on-call rota filled; first real alerts reach the right people.
- [ ] Maintenance windows from the ServiceNow change calendar are in place.
- [ ] Runbook updated with your URLs, contacts and restore times.
- [ ] Hand-over to the on-call team: a 30-minute walk-through of Home, Problems, Approvals and Fix actions.
- [ ] Run `prod-readonly.spec.ts` against production.
- [ ] One week of hypercare: check Platform health every morning.

### Task 18 (later): Conjur

- [ ] When Conjur is ready, set `SENTINEL_SECRET_PROVIDER=conjur` in staging, test, then production. The code is in `backend/sentinel/secrets/conjur.py`.

---

## Sign-off checklist

| # | Item | Staging | Production |
|---|---|---|---|
| 1 | Servers, PostgreSQL, VIP, NAS, certificates, firewall | ☐ | ☐ |
| 2 | AD groups and service accounts | ☐ | ☐ |
| 3 | All secrets in CyberArk, none in env | ☐ | ☐ |
| 4 | `setup-check` shows no gap | ☐ | ☐ |
| 5 | Real inventory loaded, `inventory check` passes | ☐ | ☐ |
| 6 | Bundle checksums compared with the published ones | ☐ | ☐ |
| 7 | ClickHouse replicas and TLS | ☐ | ☐ |
| 8 | `doctor` green on both VMs, `smoke` passes | ☐ | ☐ |
| 9 | Agents reporting (first wave / all) | ☐ | ☐ |
| 10 | ClickHouse, LDAP, ServiceNow, fix actions, AI tested | ☐ | n/a |
| 11 | Failover and store-down tests | ☐ | n/a |
| 12 | Backup restore drill, times in the runbook | ☐ | ☐ |
| 13 | Playwright suite passes | ☐ | `prod-readonly` ☐ |
| 14 | Duplicate schedule and dashboard checks merged | ☐ | ☐ |
| 15 | Two-week soak passed | ☐ | n/a |
| 16 | Go-live checklist done | n/a | ☐ |
