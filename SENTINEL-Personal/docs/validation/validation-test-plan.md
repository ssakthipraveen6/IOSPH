# SENTINEL validation test plan (things not testable in the cloud)

Written 4 Dec 2026. These checks need Windows, the real app APIs, CyberArk or real servers, so
they could not be run where the code was built. Everything else (491 backend tests, 77 UI tests,
7 browser tests, all 37 pages) already passes.

## Rules for whoever runs this

- **Do not change any code or config in the repository while validating.** Report what you see. If a
  step fails, record the exact command, the full output and the step ID, then carry on with the next step.
- **Never paste secrets, tokens, passwords or full licence keys into the report.** Replace them with `***`.
- **Do not run git commands.**
- **Shell commands:**
  - Laptop steps use Git Bash in `SENTINEL-Personal`, with forward slashes: `.venv/Scripts/python`, `taskkill //F //IM`.
  - VM steps use PowerShell as Administrator.
- **Fill in the report template at the end:** one row per step ID, with PASS, FAIL or SKIP (give the reason for every SKIP).

Where each part runs:

| Code | Where | Needs |
|---|---|---|
| L | Praveen's laptop, the local `SENTINEL-Personal` folder | Python 3.12 `.venv`, Node 20+, PostgreSQL 16 or SQLite |
| S | Staging Windows VM (site 1) | Offline bundle, `sentinel.env` filled, CyberArk CCP reachable |
| S2 | Second Windows VM (site 2) | Same as S |
| R | RHEL 9 ClickHouse VMs | `pre-req/03-clickhouse-rhel` |
| A | Any machine that can reach the real app URLs | The app API tokens in CyberArk |

---

## Part 1: Laptop (L)

### L1. Rebuild and install the console commands
1. Stop anything running first: `taskkill //F //IM node.exe`, `taskkill //F //IM esbuild.exe`, and close any `uvicorn` window.
2. `cd backend && .venv/Scripts/pip install -e ".[dev]"`
3. `ls .venv/Scripts/ | grep -i sentinel`

**Expected:** `sentinel.exe` and `sentinel-launch.exe` are listed.

### L2. Frontend dependencies are current
1. `cd frontend && npm ci`. If you get EPERM on `esbuild.exe`, stop all node processes or pause OneDrive, then run it again.
2. `npx vite --version` and `npx vitest --version`

**Expected:** vite 8.x and vitest 5.x, not 5.4 / 2.1.

### L3. Full local test suites
1. `cd backend && .venv/Scripts/python -m pytest -q`
2. `cd frontend && npx tsc -b --noEmit && npx vitest run && npm run build`

**Expected:** 0 failures, 0 errors. Record the counts (backend should be 491 or more, vitest 77 or more).

### L4. Database migrations on PostgreSQL
1. Set `SENTINEL_DATABASE_URL` (PostgreSQL) and `SENTINEL_DATABASE_PASSWORD_SECRET`, or `SENTINEL_SECRET_<NAME>` for a dev password.
2. `cd backend && .venv/Scripts/python -m alembic upgrade head`
3. `.venv/Scripts/python -m alembic current`

**Expected:** ends at `0019_alert_ack_oncall (head)` with no error.

### L5. One command starts everything (dev)
1. Make `backend/sentinel.env` from `config/sentinel.env.example`, with `SENTINEL_ENVIRONMENT=staging`, `SENTINEL_DIRECTORY=fake` and `SENTINEL_SECRET_PROVIDER=env`.
2. `cd backend && .venv/Scripts/sentinel-launch --env sentinel.env all --port 8000`
3. Second window: `curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/livez` (200; `/api/health` needs sign-in and answers 401)
4. Third window: `cd frontend && npm run dev`, open http://localhost:5173 and sign in as `dev` / `dev`.
5. Press Ctrl+C in the first window.
6. `tasklist | grep -i -E "python|victoria|otelcol"`

**Expected:**
- Step 2 prints `skipped victoriametrics (program not found ...)` and `skipped gateway ...` unless those programs are installed, then `started api` and `started worker`.
- Step 3 returns 200 or 401.
- Step 4 shows the UI.
- After Ctrl+C, no SENTINEL python, victoria or otelcol process is left (step 6). Note how many seconds the shutdown took.

### L6. `--only` and bad input
1. `.venv/Scripts/sentinel-launch --env sentinel.env --only api all --port 8000`, then Ctrl+C.
2. `.venv/Scripts/sentinel-launch --env sentinel.env --only api,web all`

**Expected:** step 1 starts only the API. Step 2 stops at once with `unknown part web`.

### L7. One part dies, the rest stop
1. Start as in L5.
2. Find the worker's PID in Task Manager (the `python -m sentinel.launch ... worker` process) and end it.

**Expected:** within about 2 seconds the first window prints `worker stopped with exit code ...; stopping the rest`, the API stops too, and the command exits with a non-zero code (`echo $?`).

### L8. Inventory check and setup-check with the example inventory
1. `cd backend && .venv/Scripts/sentinel inventory check ../fixtures/inventory-example`
2. `SENTINEL_INVENTORY_DIR=../fixtures/inventory-example .venv/Scripts/sentinel setup-check`

**Expected:**
- Step 1: all 17 apps, no error lines.
- Step 2 lists placeholders file by file, including:
  - `hosts/teamcity.ini: node group agents: 100 placeholder host(s)`;
  - `jenkins.yaml: node group controllers: expected_count is 0`.
- Record the Inventory YAML total.

### L9. Agent config for a host from a hosts file
1. `.venv/Scripts/sentinel agents render --hosts tc-agent-001.example.internal jnk-jump-01.example.internal --out ../_agent-test`
2. Open the two `collector.yaml` files.
3. Delete `../_agent-test` afterwards.

**Expected:**
- The TeamCity agent gets the Windows template (Windows event log receiver), and the Jenkins jump server gets the Linux one (journald).
- Both files exist with no `Host ... is not listed` error.

### L10. Hosts file error handling in the UI
1. Copy `fixtures/inventory-example` to a scratch folder and point `SENTINEL_INVENTORY_DIR` at it.
2. Start the app (L5).
3. In `hosts/bitbucket.ini`, put `bb-jump-01.example.internal` under both `[windows]` and `[linux]`, then click **Reload now** on the Inventory page.
4. Undo the change, reload, then delete the scratch folder.

**Expected:**
- After step 3, the Inventory page shows an error for `bitbucket.ini` naming the host and both groups. Bitbucket keeps its last good data.
- After the undo and reload, the error is gone.

---

## Part 2: Windows VM install and services (S, S2)

### S1. PowerShell scripts parse (Pester)
1. `Invoke-Pester .\pre-req\01-windows-services\tests\install.Tests.ps1`

**Expected:** all pass. This includes `sentinel.ps1` parsing in Windows PowerShell 5.1.

### S2. Fresh install
1. `.\pre-req\01-windows-services\install.ps1`. The first run creates `C:\sentinel\config\sentinel.env` and stops.
2. Fill every `FILL` in it, then run `install.ps1` again.

**Expected:**
- The second run passes setup-check, runs migrations, renders the gateway config, registers 4 services, starts them and runs doctor.
- `Get-Service victoriametrics,otelcol-gateway,sentinel-api,sentinel-worker` shows all four Running with StartType Automatic.

### S3. `sentinel.ps1 status`
1. `.\pre-req\01-windows-services\sentinel.ps1 status`, in Windows PowerShell 5.1.
2. The same command in PowerShell 7 (`pwsh`), if installed.

**Expected:** 4 rows Running / Automatic, then `API health: HTTP 200`. It must not fail on `-SkipCertificateCheck` in 5.1. If the certificate is internal and 5.1 cannot reach the API, record the exact message.

### S4. `sentinel.ps1 stop` / `start` / `restart`
1. `.\pre-req\01-windows-services\sentinel.ps1 stop` and note the order the services are printed in.
2. `.\pre-req\01-windows-services\sentinel.ps1 start`
3. `.\pre-req\01-windows-services\sentinel.ps1 restart`

**Expected:**
- Stop runs in the order worker, api, gateway, victoriametrics, and all four end Stopped.
- Start runs in the order victoriametrics, gateway, api, worker, and all four end Running, followed by status output.
- Restart does both.
- In Task Manager, no orphan `otelcol-contrib.exe` or `victoria-metrics-prod.exe` remains after stop.

### S5. `sentinel.ps1 logs` and non-admin
1. `.\pre-req\01-windows-services\sentinel.ps1 logs`
2. In a non-admin PowerShell, `.\pre-req\01-windows-services\sentinel.ps1 start`

**Expected:** step 1 shows the last 40 lines of each `*.err.log` (or `(no log yet)`). Step 2 stops with `Run this as Administrator.`

### S6. Automatic restart after a crash
1. End the `sentinel-api` python process in Task Manager.
2. Wait 15 seconds, then run `sentinel.ps1 status`.

**Expected:** `sentinel-api` is Running again (WinSW restarts it after 5 s).

### S7. Start at boot
1. Reboot the VM.
2. Without logging in to start anything, run `sentinel.ps1 status`.

**Expected:** all 4 Running, API health 200.

### S8. Nightly backups registered
1. `Get-ScheduledTask -TaskName "SENTINEL backup*" | Select TaskName,State`
2. On S, `Start-ScheduledTask "SENTINEL backup postgres"` and check that a new dump appears on the NAS path.

**Expected:**
- On S (site 1), both the postgres and victoria tasks exist.
- On S2 (site 2), only the victoria task exists.

### S9. Upgrade and rollback
1. `.\pre-req\01-windows-services\upgrade.ps1` from a newer bundle, then `sentinel.ps1 status`.
2. `.\pre-req\01-windows-services\upgrade.ps1 -Rollback`, then `sentinel.ps1 status`.

**Expected:** both end with 4 services Running and API health 200. `C:\sentinel\previous` holds the older release.

### S10. Secrets and doctor
1. `C:\sentinel\current\venv\Scripts\sentinel setup-check --fetch`
2. `C:\sentinel\current\venv\Scripts\sentinel doctor`
3. `[Environment]::GetEnvironmentVariables("Machine").Keys | Select-String SENTINEL`

**Expected:**
- Step 1: every secret in `config\secrets.yaml` that the inventory uses is read from CyberArk. List any that fail, by name only.
- Step 2: doctor passes.
- Step 3: no secret values appear in machine environment variables.

---

## Part 3: Real app APIs (A)

Run these against **staging** app instances first. For each one, save the fixture file and attach it to the
report. The capture tool removes tokens, passwords and keys. Check the file before attaching it anyway.

`sentinel capture-fixtures --app <app> --out <folder> --endpoints <path> [<path> ...]`

### A1. Jenkins Operations Center: controller detection
1. Capture the controller tree:
   ```
   sentinel capture-fixtures --app jenkins --out ./fixtures-jenkins --endpoints "/api/json?tree=jobs[name,fullName,url,_class,online,state,endpoint,approved,jobs[name,fullName,url,_class,online,state,endpoint,approved,jobs[name,fullName,url,_class,online,state,endpoint,approved]]]"
   ```
2. In the UI open **Applications**, then **CloudBees Jenkins**, then the **Ops** tab.
3. Check the `controllers` node group on the Jenkins overview.

**Expected:**
- The Ops tab lists every controller by name, with Status online or offline matching the Operations Center UI.
- Controllers with a known URL also show executors, queue and version.
- The node group shows `<online> / <expected_count> online`.

**Report:**
- Do the controller items have the fields `online`, `state` and `endpoint`? List the actual field names that hold the status and the controller URL. **This is the main open question.**
- Total controllers in the UI vs the Operations Center UI.

### A2. Controller count and status metrics
1. After 15 minutes, open Metrics explorer and query `jenkins_controllers_total`, `jenkins_controllers_online` and `jenkins_controller_up`.

**Expected:** the numbers match A1. There is one `jenkins_controller_up` series per controller, with value 0 for offline ones.

### A3. Bitbucket repository count
1. `sentinel capture-fixtures --app bitbucket --out ./fixtures-bitbucket --endpoints "/rest/api/1.0/repos?limit=25"`
2. Compare the Applications page **Size** for Bitbucket with the repository count in Bitbucket admin.

**Expected:** the counts match. If the UI number is smaller, the monitoring token cannot read all projects: record that.

**Report:** how long one full count takes. Time `GET /rest/api/1.0/repos?limit=1000` pages by hand if needed.

### A4. Artifactory repository count
1. `sentinel capture-fixtures --app artifactory --out ./fixtures-artifactory --endpoints /artifactory/api/repositories /artifactory/api/replications`
2. Compare the UI Size with the repository total in Artifactory admin.

**Expected:** the counts match. Also confirm that the `/artifactory/api/replications` response is a list. That check is open from the replication-lag work.

### A5. Argo CD project count
1. `sentinel capture-fixtures --app argocd --out ./fixtures-argocd --endpoints /api/v1/projects`
2. Compare with `argocd proj list | wc -l` (minus the header line).

**Expected:** the counts match. The token needs `projects, get`.

### A6. TeamCity project count
1. `sentinel capture-fixtures --app teamcity --out ./fixtures-teamcity --endpoints "/app/rest/projects?fields=count,project(id)"`
2. Compare with the number of projects in TeamCity Administration, not counting `<Root project>`.

**Expected:** the counts match.

### A7. Count refresh interval
1. Set `SENTINEL_APP_COUNTS_INTERVAL_S=120` on staging and restart the worker.
2. Add or archive one Argo CD project.

**Expected:** the UI count changes within about 3 minutes. Set the interval back to 900 afterwards.

### A8. Version and licence for every app
1. Open **Security & EOL** and **Licences**.

**Expected:** every app with a URL shows a version. Licence days show for apps whose licence endpoint is filled in. Record each app that shows "not configured" or an error.

---

## Part 4: Real servers and data flow (S, R)

### D1. Agent rollout to one wave
- Follow `pre-req/02-agent-and-probe/README.md`.
  - Windows: `.\pre-req\02-agent-and-probe\windows\Invoke-Wave.ps1 -Hosts <host1>,<host2> -BundleDir <agent bundle folder> -RenderedRoot <rendered configs folder>` (render first with `sentinel agents render`).
  - Linux: `ansible-playbook -i <hosts file> pre-req/02-agent-and-probe/ansible/site.yml --limit <2 hosts>`.
- **Expected:**
  - Both hosts appear on the Hosts page within 2 minutes, with the right OS (taken from `[windows]` / `[linux]` in the hosts file).
  - CPU, memory and disk show values.
  - `-Rollback` / `rollback.yml` removes the agent cleanly.

### D2. Hosts file drives OS and counts
- Put the 2 real hosts in the app's `hosts/<app>.ini` under the right OS group and role group, then click **Reload now**.
- **Expected:** the node group shows `2 / <expected_count> online`, and setup-check no longer lists them as placeholders.

### D3. ClickHouse logs
- Run `pre-req/03-clickhouse-rhel/install-rhel.sh` on both RHEL VMs and the coordinator, following its README.
- Then send a test log line from an agent host.
- **Expected:** the line shows in **Logs** within 1 minute. Logs keep flowing when one ClickHouse VM is stopped.

### D4. Gateway config follows switches
- On the Features page, switch one database collector off. Wait 2 minutes.
- **Expected:** `C:\sentinel\config\gateway.yaml` no longer has that receiver, `gateway.yaml.prev` exists, and `otelcol-gateway` is still Running.

---

## Part 5: Integrations (S)

| ID | Check | Expected |
|---|---|---|
| I1 | Sign in with a real AD account in each SENTINEL group (viewer, operator, manager, admin) | Each sees only what their role allows; a non-member is refused |
| I2 | Create a P2 problem and approve it as operator, then as a different manager | Two linked ServiceNow incidents are created (internal + owner team) |
| I3 | Leave a critical alert unacknowledged for `SENTINEL_ESCALATION_AFTER_MIN` minutes | The secondary on-call person from the rota gets one email; Acknowledge stops it |
| I4 | Ask SENTINEL a question about a real app | The answer comes from the internal AI API; no request leaves the network (check the proxy logs) |
| I5 | Open a maintenance window on one component, then raise an alert on it | No page or email is sent; the alert shows as in maintenance |

---

## Part 6: Plan 14 items not checked in the cloud (P)

### P1. Gateway config with tracing
- Set `tracing.enabled: true` on one staging app, run `sentinel render-gateway`, then `otelcol-contrib validate --config gateway.yaml` (0.160.0). The cloud run could not download the collector, so the tail_sampling, spanmetrics and servicegraph blocks were checked only for structure. PASS = validate exits 0.

### P2. Java agent end to end
- `sentinel agents render-tracing --app <app> --out out\`; add the settings to one staging JVM; restart. Within 5 minutes `/services` lists the service, `/traces` shows traces, and ClickHouse has `sentinel.otel_traces`. Note the real `SpanKind` and `StatusCode` values in a row (the code accepts both `Server`/`SPAN_KIND_SERVER` and `Error`/`STATUS_CODE_ERROR`).
- Check the metric names in VictoriaMetrics: `traces_span_metrics_calls_total`, `traces_span_metrics_duration_milliseconds_bucket`, `traces_service_graph_request_total`. If they differ, report them.

### P3. Probe connections
- On one Windows and one RHEL host with the new probe, check that `POST /api/ingest/connections` returns 200 in the probe log and that Inventory > Discovered lists `connects_to` links within 10 minutes.

### P4. Kubernetes volumes and mount events
- With a read-only token, `discover_k8s_volumes` writes `mounts` links for NFS PVs; report the PV spec of one CSI volume if none appear. Report whether FailedMount events reach ClickHouse logs with the text `FailedMount`.

### P5. ServiceNow incident window
- Run the `missed_detections` job once (or wait for 03:00 UTC). Check the integration user's time zone is UTC (the incident query uses `gs.dateGenerate`). Report whether `snow_ci` values in the YAML are CI sys_ids or names: the change and incident sync match on the `cmdb_ci` sys_id.

### P6. Avi VIP addresses
- Check that `has_address` links appear for every VS (field names `vip[].ip_address.addr` / `floating_ip.addr` on your controller version).

### P7. Data readiness on staging
- Attach the output of `sentinel readiness --markdown --fetch` to the report.

## Part 7: SSO, rota sync, open issues and server OS (Q)

Built 2026-12-05 and tested with fakes only. Check each on staging and report PASS or FAIL with what you saw.

### Q1. SSO sign-in
Set `SENTINEL_SSO_ENABLED=true`, issuer and client id. On the login page click "Sign in with SSO". PASS: you land back on the page you opened, signed in with the right role; `/api/auth/me` shows your AD account name (not an e-mail); the Access & audit page shows `auth.login` with `via: sso`. Also try a user in no SENTINEL group (PASS: the login page says so). If the role is wrong, look at the `groups` claim: it must carry group names, not object IDs.

### Q2. SSO hourly re-check
Stay signed in for over an hour, then remove yourself from the SENTINEL group in AD. PASS: within the next request after the hour you are signed out (with `SENTINEL_SSO_LDAP_RECHECK=true`).

### Q3. Rota from the wiki
Set `SENTINEL_ROTA_URL` to the workbook's download URL. PASS: Alerts & On-Call says "Last read ...: N shifts" within the hour and shows today's on-call person. Break the token: PASS: the page shows the error and keeps the old rota.

### Q4. Open issues
Add an `issues:` block to one app, set `SENTINEL_JIRA_URL` (and `SENTINEL_JIRA_API=cloud` if it is Jira Cloud) and/or `SENTINEL_GITHUB_API_URL`. PASS: within 15 minutes the Open issues view lists the same open issues as Jira/GitHub, links open the right issue, and Data readiness shows Jira/GitHub as flowing.

### Q5. Server OS
After the probe's daily package upload, open Versions & drift. PASS: the OS donut counts match the servers, Windows shows as "Windows Server 2016/2019/2022", RHEL as "RHEL 8/9", and a server on an older OS than its group is listed under Version drift.

## Part 8: Journeys, Kubernetes values, Dynatrace, NAS over SNMP, Avi and certificates (R)

Built 2026-12-05 and tested with fakes (SNMP also against a real net-snmp agent). Check each on staging.

### R1. Golden journeys
Add one `journeys:` entry to an app (an `http` step to its sign-in page and, if you have a test account, a `jenkins` or `upload_download` step). PASS: within 5 minutes Health checks → Journeys lists it as passing with its time; break the URL and PASS: the failed step and its error show, and `journey_up` is 0.

### R2. Kubernetes collectors
Run `sentinel agents render-k8s --app <app> --out <dir>` and install both releases with Helm. PASS: `helm install` accepts both values files with the chart version you use, the pods run, and Kubernetes shows the cluster's nodes and pods.

### R3. Avi
Run `sentinel capture-avi --out <dir> --vs <a VIP name>` and attach the files it writes (private keys are removed). PASS: Avi & NAS shows each VIP up/down, pool members up of total, response time and errors; Certificates & licences lists the VIP's certificate with the right expiry. Note the `not_after` format and the metric `series[].header.name` values if they differ.

### R4. Certificates
PASS: a certificate seen by a URL check and on its Avi VIP is listed once, with both places under "Where".

### R5. Dynatrace (only if you use it)
Set `SENTINEL_DYNATRACE_URL`, the token and one app's `dynatrace.management_zones`. PASS: "From Dynatrace" on Alerts & on-call lists the same open problems as Dynatrace, linked to the right app.

### R6. NAS over SNMP (only for filers read this way)
Set `protocol: snmp`, `filer_host`, `volumes` and the community secret on one share. PASS: Avi & NAS shows its used and total bytes matching the filer.

## Report template

Save the report as `docs/validation-report-<date>.md` and attach the fixture folders separately.

```
# SENTINEL validation report, <date>
Run by: <name/tool>   Machines: L=<laptop> S=<vm> S2=<vm> R=<vms>   Build: <bundle version or folder date>

| ID | Result | Notes / numbers |
|----|--------|-----------------|
| L1 | PASS | sentinel.exe and sentinel-launch.exe present |
| ...| FAIL | <command> -> <first error line>; full output in appendix A |
| A1 | PASS | 14 controllers (OC UI: 14). Status field: online. URL field: endpoint |

## Answers to the open questions
1. Jenkins OC controller fields (A1): ...
2. Bitbucket full count time (A3): ...
3. Artifactory replications response shape (A4): ...
4. sentinel.ps1 in Windows PowerShell 5.1 (S3): ...

## Appendix A: full output of every FAIL
```
