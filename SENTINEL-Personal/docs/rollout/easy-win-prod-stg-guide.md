# SENTINEL End-to-End Release & Implementation Plan (HVD -> STG -> PROD)

> **Purpose:** One complete, step-by-step release playbook for a human operator to take verified `SENTINEL-Personal` code from this PC to a second HVD, prove Staging, and cut over safely to Production — **with zero coding required during rollout (endpoints & config only).**
>
> **Companion Reference Docs:**
> - Exact key-by-key & line-by-line settings dictionary: [production-readiness-map.md](production-readiness-map.md)
> - Formal STG/PROD Sign-off Table: [go-live-checklist.md](go-live-checklist.md)
> - Server Ops & Backup/Restore Runbook: [RUNBOOK.md](RUNBOOK.md)
> - CLI & Port Quick Reference: [cli-debug-guide.md](cli-debug-guide.md)
> - Inventory Schema (`log_rules`, `site`, `journeys`, `issues`): [../guides/inventory.md](../guides/inventory.md)

---

## Release Status & Pre-Flight Baseline

- **Code status:** Complete (`backend pytest`: **735 passed, 2 skipped**; `probe pytest`: **17 passed**; `frontend vitest`: **59 files / 140 passed**, `tsc`: 0 errors, `eslint`: 0 errors; Playwright E2E: **11 passed**).
- **Offline bundle binaries pinned in** [versions.json](../../infra/deploy/versions.json): Python `3.12.10`, VictoriaMetrics `v1.101.0`, `otelcol-contrib 0.160.0`, `WinSW v2.12.0`, and `opentelemetry-javaagent 2.27.0` (all SHA-256 verified, zero `FILL` values).

---

## Roadmap at a Glance (Easy Win -> Full Production)

| Stage | Goal | Who | Typical Time |
| --- | --- | --- | --- |
| **Stage 0 (Win 0)** | Clean copy to HVD #2 + boot Demo UI locally | You alone | 30 mins |
| **Stage 1 (Win 1)** | First real pilot app (`sonarqube`) turns green on HVD #2 (read-only) | You + 1 DB + 1 app token | 1 day |
| **Stage 2 (Win 2)** | Raise Day-1 infra tickets -> build bundle -> install STG VMs & ClickHouse | You + infra teams | 1–3 weeks *(ticket wait)* |
| **Stage 3 (Win 3)** | Deploy pilot agents in STG -> prove LDAP, ServiceNow, failover, backups | You + app owners | 2–3 days |
| **Stage 4 (Win 4)** | Scale all apps 2–3 at a time -> optional integrations -> 2-week STG soak | You + SRE team | 2 weeks |
| **Stage 5 (Win 5)** | Production cutover -> staged agent rollout -> read-only smoke -> hypercare | You + Change Board | 1–2 weeks |
| **Stage 6 (Day 2)** | Zero-downtime upgrades, instant rollback, and Conjur migration | Operations | Ongoing |

> **Pro tip:** Raise every **External Team Request in Step 2.1** on **Day 1** (even while you complete Stages 0 and 1), because infrastructure/firewall/CyberArk tickets take the longest lead time.

---

## Golden Rules (Read Before Copying Any File)

1. **Do NOT use OneDrive on HVD #2 or servers.** Work in a short plain local folder: `C:\work`. OneDrive locks SQLite/venv files and breaks deep `node_modules` paths.
2. **Keep Code and Real Settings Separate on HVD #2:**
   - `C:\work\SENTINEL-Personal` = **code only** (copied from this PC; never edit real company hostnames inside here on HVD #2, or future code drops overwrite them).
   - `C:\work\sentinel-config` = **your real endpoints & inventory** (`stg\sentinel.env`, `prod\sentinel.env`, `inventory\`, `secrets.yaml`, `corp-ca.pem`). Never copy this folder back to OneDrive or this PC.
3. **Never exclude folders named `logs/` when copying!** Both `frontend\src\views\logs\` (`LogsView.tsx`) and `backend\sentinel\logs\` are core application code packages. Never run `robocopy /XD logs` or ZIP filters on `logs`! Use full paths when excluding build caches (see Step 0.1).
4. **No secret values in `sentinel.env` or Git.** `*_SECRET` keys hold CyberArk object names only. Temporary `SENTINEL_SECRET_*` values in gitignored `secrets.local.env` work **only** when `SENTINEL_ENVIRONMENT=staging` (`backend/sentinel/secrets/env.py`); PROD refuses startup if `env` secrets or `fake` auth are set.

---

## Stage 0 (Easy Win 0 — 30 Mins): Package Code Cleanly & Boot HVD #2

### Step 0.1 — Create a clean code ZIP on this PC (no Git needed)
Run in **PowerShell** on this PC. Using full paths after `/XD` ensures `.venv`, `node_modules`, and `dist` are skipped while `backend\sentinel\logs`, `backend\sentinel\inventory`, and `frontend\src\views\logs` are **kept intact**:

```powershell
$d   = Get-Date -Format yyyy-MM-dd
$src = "C:\Users\sspra\OneDrive\Desktop\iosph2\SENTINEL-Personal"
$tmp = "C:\Temp\SENTINEL-Personal-$d"

if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
robocopy $src $tmp /E `
  /XD "$src\backend\.venv" "$src\frontend\node_modules" "$src\frontend\dist" "$src\frontend\test-results" "$src\dist-bundle" __pycache__ .pytest_cache sentinel.egg-info `
  /XF *.db *.sqlite secrets.local.env /R:1 /W:1

Compress-Archive -Path $tmp -DestinationPath "C:\Temp\SENTINEL-Personal-$d.zip" -Force
```

**Verify:** Robocopy finishes with `FAILED : 0`, and both paths exist inside `$tmp`:
```powershell
Test-Path "$tmp\frontend\src\views\logs\LogsView.tsx"
Test-Path "$tmp\backend\sentinel\logs\__init__.py"
```
Transfer `C:\Temp\SENTINEL-Personal-<date>.zip` to HVD #2 using your approved internal transfer mechanism and unzip into `C:\work\SENTINEL-Personal`. *(Keep the previous zip on HVD #2 when upgrading later: rename old folder to `SENTINEL-Personal-old`, extract new code, rebuild venv/`node_modules`, and `C:\work\sentinel-config` stays untouched!)*

### Step 0.2 — Install HVD #2 prerequisites (once)
1. **Python 3.12 (`3.12.10` recommended)** installed for **all users** at `C:\Program Files\Python312\python.exe` *(check "Add to PATH")*. Do **not** substitute Python 3.11 or 3.13 (`install.ps1` line 45 enforces exact Python `3.12` on Windows servers).
2. **Node.js `22.13+` LTS or `24` LTS** (tested with Node `v24.14.1` / npm `11.11.0`; `vitest 5` / `jsdom 29` require `^22.13 || >=24`).
3. *(If HVD #2 has no direct PyPI/npm internet access)* Configure internal Artifactory mirrors:
   ```powershell
   pip config set global.index-url <internal-pypi-simple-url>
   npm config set registry <internal-npm-registry-url>
   ```

### Step 0.3 — Verify files & rebuild dependencies on HVD #2
```powershell
cd C:\work\SENTINEL-Personal
Test-Path .\frontend\src\views\logs\LogsView.tsx   # Must be True!
Test-Path .\backend\sentinel\logs\__init__.py       # Must be True!

cd C:\work\SENTINEL-Personal\backend
& "C:\Program Files\Python312\python.exe" -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

cd C:\work\SENTINEL-Personal\frontend
npm ci
```

*(Optional baseline sanity check on HVD #2: `backend\.venv\Scripts\python.exe -m pytest -q` -> `735 passed, 2 skipped`; `frontend\npx vitest run` -> `59 files / 140 passed`.)*

### Step 0.4 — Boot locally in Demo Mode (`Win 0 Check`)
```powershell
cd C:\work\SENTINEL-Personal
.\start-dev.ps1
```
**What good looks like:** Two PowerShell windows start (`API :8000` and `Vite :5173`) and Chrome opens `http://localhost:5173`. Sign in as `dev` / any password and pick **DEMO** in the top bar — every screen shows sample data.
*(Note: Local SQLite in Demo Mode does not run real background pollers because the worker requires a PostgreSQL advisory lock — see Stage 1.)*

---

## Stage 1 (Easy Win 1 — Day 1): Get 1 Real App Green on HVD #2

Pick a small, read-only pilot app first: **SonarQube** (`6` hosts, simple REST token) rather than Jenkins (`258` hosts). You only need URL/API connectivity — **no host agents yet**.

### Step 1.1 — Get 1 small STG PostgreSQL database & CA bundle
- Ask DBA team for a sandbox DB `sentinel_hvd` (user `sentinel_hvd`, PostgreSQL 16, port `5432` open from HVD #2) — *required because `backend/sentinel/worker.py` (`LeaderLock`) uses `pg_try_advisory_lock` and skips collection jobs on SQLite*.
- Save your company Root/Intermediate CA chain (Base-64 PEM) to `C:\work\sentinel-config\corp-ca.pem`.
- Copy VictoriaMetrics **v1.101.0** (`victoria-metrics-windows-amd64-v1.101.0.zip`, SHA-256 `13b3720090524a38fcc38f81c14ed69d9b89fe33c085fb6ebe056aa08a500a3a` in [versions.json](../../infra/deploy/versions.json)) and unzip `victoria-metrics-windows-amd64-prod.exe` into `C:\work\tools\`.

### Step 1.2 — Create staging-only HVD secrets & real pilot inventory
1. Create `C:\work\sentinel-config\secrets.local.env`:
   ```ini
   SENTINEL_SECRET_SONARQUBE_TOKEN=<your-sonarqube-readonly-token>
   SENTINEL_SECRET_POSTGRES_PASSWORD=<your-sentinel_hvd-db-password>
   SENTINEL_SECRET_SESSION_SIGNING_KEY=<any-32-plus-char-random-string>
   ```
2. Copy `C:\work\SENTINEL-Personal\inventory` -> `C:\work\sentinel-config\inventory`. Edit **only** this copy:
   - Open `C:\work\sentinel-config\inventory\apps\sonarqube.yaml`:
     - Line `17`: replace `https://sonarqube.example.internal` with your real **PROD** SonarQube URL.
     - Line `55`: replace `https://sonarqube-stg.example.internal` with your real **STG** SonarQube URL.
     - Lines `4`, `5`, `15`, `24`, `33`, `44`, `52`: update `owner_group:` and `snow_ci:` *(note: `setup-check` does not catch generic fake `owner_group`/`snow_ci`, so verify by eye)*.
     - For Day 1 before VIP/DB/NAS are connected, add `    enabled: false` (4 spaces indent) under `vip` (line `20`), `db` (line `29`), and `nas` (line `40`).
   - Open `C:\work\sentinel-config\inventory\hosts\sonarqube.ini`:
     - Replace `*.example.internal` on lines `9–12`, `16`, `19`, `22`, `26` with real server names matching `expected_count` (or adjust `expected_count` in YAML).
   - For the **other 16 apps** (`inventory\apps\<app>.yaml`): change `enabled: true` -> `enabled: false` temporarily *(do not edit `_TEMPLATE.yaml`)*.
   - Open `inventory\shared.yaml`: update line `75` (`host:`) to your AD host and line `87` (`metadata_url`) if using SSO later.

### Step 1.3 — Create `C:\work\sentinel-config\hvd-stg.env` & launch locally
Create `C:\work\sentinel-config\hvd-stg.env`:

```ini
SENTINEL_ENVIRONMENT=staging
SENTINEL_ENVIRONMENTS=["prod","staging"]
SENTINEL_INVENTORY_DEFAULT_ENV=prod
SENTINEL_DEMO_ENV=false
SENTINEL_DIRECTORY=fake
SENTINEL_ADMIN_USERS=["dev"]
SENTINEL_SECRET_PROVIDER=env
SENTINEL_LOCAL_SECRETS_FILE=C:\work\sentinel-config\secrets.local.env
SENTINEL_SECRETS_FILE=C:\work\SENTINEL-Personal\config\secrets.yaml
SENTINEL_INVENTORY_DIR=C:\work\sentinel-config\inventory
SENTINEL_DATABASE_URL=postgresql+psycopg://sentinel_hvd@<pg-host>:5432/sentinel_hvd?sslmode=verify-full&sslrootcert=C:/work/sentinel-config/corp-ca.pem
SENTINEL_DATABASE_PASSWORD_SECRET=postgres-password
SENTINEL_CA_BUNDLE=C:\work\sentinel-config\corp-ca.pem
SENTINEL_VICTORIA_NODES=["http://127.0.0.1:8428"]
SENTINEL_VICTORIA_BIN=C:\work\tools\victoria-metrics-windows-amd64-prod.exe
SENTINEL_VICTORIA_DATA_DIR=C:\work\sentinel-config\vmdata
SENTINEL_VICTORIA_LISTEN=127.0.0.1:8428
SENTINEL_VICTORIA_PASSWORD_SECRET=
SENTINEL_CLICKHOUSE_NODES=[]
SENTINEL_LOG_DIR=C:\work\sentinel-config\logs
SENTINEL_DATA_DIR=C:\work\sentinel-config\data
SENTINEL_API_METRICS_PUSH=false
SENTINEL_PUBLIC_URL=http://127.0.0.1:8000
```
*(Setting `SENTINEL_INVENTORY_DEFAULT_ENV=prod` ensures PROD URLs show under the PROD toggle even when the server runs in `staging` mode per `backend/sentinel/main.py:271`.)*

Run in **PowerShell Terminal 1** (the loop loads every setting into this window; `alembic` also reads the file named in `$env:SENTINEL_CONFIG_FILE` by itself):
```powershell
$cfg = "C:\work\sentinel-config\hvd-stg.env"
Get-Content $cfg | ForEach-Object {
  $t = $_.Trim()
  if ($t -and -not $t.StartsWith("#") -and $t.Contains("=")) {
    $k, $v = $t.Split("=", 2)
    [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim().Trim('"').Trim("'"), "Process")
  }
}
$env:SENTINEL_CONFIG_FILE = $cfg

cd C:\work\SENTINEL-Personal\backend
.\.venv\Scripts\python.exe -m sentinel.cli inventory check C:\work\sentinel-config\inventory
.\.venv\Scripts\python.exe -m sentinel.cli setup-check --fetch
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\sentinel-launch.exe --env $cfg all --host 127.0.0.1 --port 8000
```
In **Terminal 2**:
```powershell
cd C:\work\SENTINEL-Personal\frontend
npm run dev
```

**Win 1 Check:** Open `http://localhost:5173`, sign in as `dev`, wait ~2 minutes:
- **SonarQube** turns **green** on PROD and STG (`healthy` URL checks).
- **Data readiness** shows `URL checks: ok` and `App API (pack): ok` for SonarQube.
*(Tip: run `pytest` in a fresh PowerShell window, never in Terminal 1: the loop put every `SENTINEL_` setting from `hvd-stg.env` into Terminal 1, and the tests would pick them up.)*

---

## Stage 2 (Easy Win 2): Stand Up Staging (STG) Infrastructure & Servers

### Step 2.1 — Raise all external team tickets on Day 1
Use this table to open every infra request immediately (one set for **STG**, one for **PROD**):

| Request | Team | Exact Requirements |
| --- | --- | --- |
| Windows + RHEL VMs | Server team | 2 Windows VMs (`site1`, `site2`), 2 RHEL 9 ClickHouse VMs (8 vCPU, 32 GB, 1 TB), 1 RHEL 9 Keeper VM (2 vCPU, 4 GB). Smaller sizing is fine for STG. |
| Python + PG Tools | Server team | Install **exact Python 3.12** for all users at `C:\Program Files\Python312\python.exe` on both Windows VMs + PostgreSQL 16 client tools (`pg_dump.exe`) for nightly backups. |
| PostgreSQL 16 | DBA | Database `sentinel`, user `sentinel`, TLS enforced (`sslmode=verify-full`). |
| Avi Load Balancer | Network / Avi | UI VIP `:443` -> both VMs `:8443` with **`GET /livez`** health check *(never `/api/health`, which returns `401`)*. Ingest VIP `:4318` -> both VMs `:4318` with **TCP** monitor. Avi syslog -> gateway TCP `:5514`. |
| TLS Certificates | PKI | Server certs for SENTINEL UI URL, Ingest VIP, both Windows VMs, both ClickHouse nodes + `corp-ca.pem` CA chain. *(On VMs, store under `C:\sentinel\certs\`.)* |
| CyberArk CCP | CyberArk | STG & PROD AppID + Safe for SENTINEL, CCP client certs for Windows & ClickHouse VMs, objects for all `57` entries in `config\secrets.yaml`, plus Agent AppID/Safe with `SENTINEL-INGEST-TOKEN`. |
| Active Directory | AD team | Groups `sentinel-viewers`, `sentinel-operators`, `sentinel-managers`, `sentinel-admins` (put operators & managers in separate groups for dual approval) + read-only LDAP bind user (`ldap-monitor-password`). |
| Service Accounts | App owners | Read-only API token per app, read-only DB user (`<app>-db-readonly`), Avi read-only user (`avi-user`/`avi-password` + `avi-readonly`), ServiceNow integration user, limited Jenkins fix user. |
| NAS Share | Storage | SMB/UNC share for `SENTINEL_ARCHIVE_DIR` (`\\<nas>\sentinel`), writable by both Windows VMs' computer accounts (`SYSTEM`). |
| Firewall | Firewall team | Generated `PORTS-stg.md` (it now lists the DB, ClickHouse/Keeper and agent → CyberArk rows too) + ClickHouse `9440` added by hand (Step 2.4). |

### Step 2.2 — Prepare STG `sentinel.env` and `secrets.yaml`
1. Copy `C:\work\SENTINEL-Personal\config\sentinel.env.example` -> `C:\work\sentinel-config\stg\sentinel.env` (see [production-readiness-map.md](production-readiness-map.md) for every line; note `sentinel.env.example` is 2 lines higher than `sentinel.env`):
   - `SENTINEL_ENVIRONMENT=staging`, `SENTINEL_SITE=site1` (VM2 = `site2`), `SENTINEL_DEMO_ENV=false` (or `true` only on STG if keeping DEMO UI button), `SENTINEL_INVENTORY_DEFAULT_ENV=prod`.
   - `SENTINEL_PUBLIC_URL`, `SENTINEL_FORWARDED_ALLOW_IPS`, `SENTINEL_ARCHIVE_DIR=\\<nas>\sentinel`.
   - **Keep** `SENTINEL_SECRETS_FILE=C:\sentinel\config\secrets.yaml` (already in the template) so upgrades replacing `C:\sentinel\current\` never revert your Safe names.
   - **Database TLS CA:** `SENTINEL_DATABASE_URL=postgresql+psycopg://sentinel@<pg-host>:5432/sentinel?sslmode=verify-full&sslrootcert=C:/sentinel/certs/corp-ca.pem` (**NO password in URL!** Already in the template: replace `FILL-postgres-host` with your database server.)
   - **Stores & Ingest:** `SENTINEL_VICTORIA_NODES`, `SENTINEL_CLICKHOUSE_NODES` (`:8443`), `SENTINEL_INGEST_VIP`, `SENTINEL_INGEST_FALLBACKS`.
   - **CyberArk CCP & AD:** `SENTINEL_SECRET_PROVIDER=ccp`, `SENTINEL_CCP_*`, `SENTINEL_DIRECTORY=ldap`, `SENTINEL_LDAP_*`, and keep **`SENTINEL_ADMIN_USERS=[]`** and **`SENTINEL_VIEWER_USERS=[]`** (as shipped) so AD groups alone grant roles (`setup-check` flags `dev`/`admin` left there).
   - **Core integrations:** ServiceNow, Avi, SMTP, `SENTINEL_ONCALL_REGION`, `SENTINEL_NTP_SERVER`, `SENTINEL_JENKINS_URL`.
   - **Leave OFF on Day 1** *(enable in Stage 4)*: `SENTINEL_SSO_ENABLED=false`, empty `SENTINEL_JIRA_URL`, `SENTINEL_GITHUB_API_URL`, `SENTINEL_DYNATRACE_URL`, `SENTINEL_AI_BASE_URL`, `SENTINEL_ROTA_URL`, `SENTINEL_CHATOPS_ENABLED=false`.
2. Copy `C:\work\SENTINEL-Personal\config\secrets.yaml` -> `C:\work\sentinel-config\stg\secrets.yaml`. Update all `57` entries' `app_id:` & `safe:` (`...-STG` in STG, `...-PROD` in PROD).

### Step 2.3 — Validate configs on HVD #2 before touching any server
```powershell
cd C:\work\SENTINEL-Personal\backend
$env:SENTINEL_CONFIG_FILE   = "C:\work\sentinel-config\stg\sentinel.env"
$env:SENTINEL_INVENTORY_DIR = "C:\work\sentinel-config\inventory"
$env:SENTINEL_SECRETS_FILE  = "C:\work\sentinel-config\stg\secrets.yaml"

.\.venv\Scripts\python.exe -m sentinel.cli inventory check C:\work\sentinel-config\inventory
.\.venv\Scripts\python.exe -m sentinel.cli setup-check
```
**"Settings (sentinel.env)" must report `0` placeholders.** *(`Files: ... not found` is normal on HVD #2 since server certs live on the STG VMs.)*

### Step 2.4 — Generate STG firewall request safely
**Never overwrite** `infra\deploy\PORTS.md` (unit test `backend\tests\test_flows.py` checks it against `fixtures\inventory-example`). Always write your live table to a separate UTF-8 file:

```powershell
cd C:\work\SENTINEL-Personal\backend
# Keep the 3 $env: variables from Step 2.3 set
.\.venv\Scripts\python.exe -m sentinel.cli ports | Out-File -Encoding utf8 C:\work\sentinel-config\stg\PORTS-stg.md
```
**Check these rows are in the file** (`ports` prints them now):
- Both Windows VMs -> each monitored DB host on its app YAML `port:` (e.g., `5432`).
- ClickHouse nodes -> Keeper `9281` (TLS), and ClickHouse node <-> node `9009` (replica copy).
- Agent hosts -> CyberArk CCP `:443` (agents fetch `SENTINEL_INGEST_TOKEN` directly; listed once `SENTINEL_CCP_URL` and `SENTINEL_AGENT_CCP_APP_ID` are filled).

**Add by hand** before submitting to the Firewall team: `9440` (ClickHouse TLS native) between `ch1` and `ch2`, and `9234` (Keeper raft) only if you run more than one Keeper VM.

Switched-off apps and components are left out automatically. A `*.example.internal` row means a switched-on app still has a placeholder: fix it in the inventory and run `ports` again.

### Step 2.5 — Build the offline Windows bundle
On a build machine (or HVD #2) with internet/Artifactory mirror access:
```powershell
cd C:\work\SENTINEL-Personal\backend
.\.venv\Scripts\python.exe -m pip install pyinstaller   # once on build machine
cd C:\work\SENTINEL-Personal
# If GitHub is blocked behind an internal mirror: $env:SENTINEL_DOWNLOAD_MIRROR = "https://<mirror>"
.\infra\deploy\build-bundle.ps1 -OutDir C:\work\dist-bundle -Version 1.0.0
```
**Verify:** `C:\work\dist-bundle\sentinel-1.0.0-win-offline.zip` is created with all SHA-256 checksums verified. *(Before PROD release, also verify hashes in [versions.json](../../infra/deploy/versions.json) against upstream releases once.)*

### Step 2.6 — Install ClickHouse on the 3 RHEL 9 VMs
- Copy `infra\pre-req\03-clickhouse-rhel\clickhouse.env.example` -> `/etc/sentinel/clickhouse.env` (`ROLE`, `REPLICA_NAME`, `CH1_HOST`, `CH2_HOST`, `KEEPER_HOST`, `CCP_*`, `NAS_MOUNT`).
- Run `install-rhel.sh` as root: **Keeper VM first**, then **ch1**, then **ch2**.
- **Check:** Both replicas see each other, database `sentinel` exists on cluster `sentinel` (the gateway creates `otel_logs` itself when it sends its first logs in Step 2.7), `:8443` answers TLS cleanly, `clickhouse-password` (`sentinel_ro`) and `clickhouse-write-password` (`sentinel_rw`) work.

### Step 2.7 — Install SENTINEL on STG Windows VM 1 (`site1`) then VM 2 (`site2`)
On each STG Windows VM as **Administrator**:
1. Place certs into `C:\sentinel\certs\`: `sentinel.pem`, `sentinel.key`, `corp-ca.pem`, `ccp-client.pem`, `ccp-client.key`.
2. Create empty `C:\sentinel\config\known_hosts` (for SSH fix actions).
3. Copy `C:\work\sentinel-config\stg\sentinel.env` -> `C:\sentinel\config\sentinel.env` *(set `SENTINEL_SITE=site2` on VM 2)* and `secrets.yaml` -> `C:\sentinel\config\secrets.yaml`. *(`install.ps1` creates `C:\sentinel\config\secrets.yaml` from the bundle only when it is missing, so your filled copy is never overwritten.)*
4. Copy `C:\work\sentinel-config\inventory\` -> `C:\sentinel\inventory\` (and `excel-dashboards\` to `C:\sentinel\excel-dashboards\` if used).
5. Unzip `sentinel-1.0.0-win-offline.zip` to `C:\install\sentinel-1.0.0` and run:
   ```powershell
   cd C:\install\sentinel-1.0.0\sentinel-1.0.0
   .\pre-req\01-windows-services\install.ps1
   ```
   *(Pre-placing `C:\sentinel\config\sentinel.env` before running prevents first-run template copy exit code `2`. On VM 2 you may pass `-SkipMigrations`.)*
6. Verify Avi UI pool points to both VMs on `:8443` (`GET /livez`) and Ingest VIP points to `:4318` (TCP monitor).
7. Validate on both STG VMs:
   ```powershell
   .\pre-req\01-windows-services\sentinel.ps1 status
   cd C:\sentinel\current\backend
   $env:SENTINEL_CONFIG_FILE = "C:\sentinel\config\sentinel.env"
   ..\venv\Scripts\python.exe -m sentinel.cli setup-check --fetch
   ..\venv\Scripts\python.exe -m sentinel.cli doctor
   ..\venv\Scripts\python.exe -m sentinel.cli smoke --url https://<your-stg-url>
   ..\venv\Scripts\python.exe -m sentinel.cli readiness --fetch
   ```
8. **Log table additions (once per environment, after the gateway has sent its first logs):** on **ch1** run `sudo bash infra/pre-req/03-clickhouse-rhel/sql/apply-otel-logs-additions.sh`, then set `SENTINEL_LOGS_STORED_COLUMNS=true` in `sentinel.env` on both VMs and restart `sentinel-api` and `sentinel-worker`. **Check:** Data readiness → Logs shows `ok` (it says `not_configured` if the setting is on but the additions are missing). Details and roll back: [03-clickhouse-rhel README](../../infra/pre-req/03-clickhouse-rhel/README.md#log-table-additions).
   **Win 2 Check:** All 4 Windows services (`victoriametrics`, `otelcol-gateway`, `sentinel-api`, `sentinel-worker`) are `Running`, `doctor` is `[PASS]`, `smoke` passes, and you can sign into STG UI as an AD `sentinel-admins` user with SonarQube showing green!

---

## Stage 3 (Easy Win 3): Pilot Agents & Real-Network Drills in STG

1. **Deploy host agents on 5–10 hosts of your pilot app** (`--app` is required!). If the agent hosts do not trust your company CA in their own system store, first set `SENTINEL_AGENT_CA_BUNDLE_WINDOWS` / `SENTINEL_AGENT_CA_BUNDLE_LINUX` in `sentinel.env` to the CA file's path **on the hosts**, so agents can fetch their token from CyberArk. Then run:
   ```powershell
   cd C:\sentinel\current\backend
   $env:SENTINEL_CONFIG_FILE = "C:\sentinel\config\sentinel.env"
   ..\venv\Scripts\python.exe -m sentinel.cli agents waves --app sonarqube --size 10%
   ..\venv\Scripts\python.exe -m sentinel.cli agents render --hosts <host1> <host2> --out C:\sentinel\rendered-agents
   ```
   Roll out using `agents\ansible` (`site.yml` on Linux) or `agents\windows\Invoke-Wave.ps1` (Windows) — see `infra/pre-req/02-agent-and-probe/README.md`.
   **Check:** **Collectors & agents** shows those hosts green/reporting; **Logs** shows lines from them.
2. **Switch on pilot `db`, `vip`, `nas` components** once logins/Avi/NAS are ready -> run `ports` again (Step 2.4) and get any new rows opened -> click **Inventory -> Reload now** (or wait about a minute: SENTINEL picks up YAML edits by itself) -> **Data readiness** shows `ok`.
3. **Run every live-network proof test** (see Phase C Task 10 in [go-live-checklist.md](go-live-checklist.md)):
   - **ClickHouse & Redaction:** Search logs, create alert from search, send fake `password=`/`Bearer` log line and confirm redaction mark appears.
   - **AD RBAC:** Test sign-in from all 4 groups (`viewer`, `operator`, `manager`, `admin`) + confirm user in no group is refused.
   - **ServiceNow & Fixes:** Verify changes appear; trigger dual approval (different operator + manager) -> confirm 2 linked incidents created once; test 1 harmless fix action (Jenkins/SSH/WinRM).
   - **Failover:** Run `.\pre-req\01-windows-services\sentinel.ps1 stop` on VM 1 -> verify UI & metrics keep serving via Avi VIP on VM 2 -> start VM 1 again. Test stopping 1 ClickHouse node & 1 VictoriaMetrics node cleanly.
   - **Backup & Restore Drill:** Confirm nightly scheduled PostgreSQL & VictoriaMetrics backups land on NAS (`infra/deploy/backup/`), restore PG to an empty staging DB & VM backup via `vmrestore`, and record restore times in [RUNBOOK.md](RUNBOOK.md).

---

## Stage 4 (Easy Win 4): Scale Apps, Add-Ons & 2-Week Soak

1. **Onboard remaining apps 2–3 at a time:** Set `enabled: true` in `inventory/apps/<app>.yaml`, fill real hosts/URLs/VIPs/DBs/NAS (and `render-k8s` Helm values for Kubernetes apps), run `inventory check`, update `PORTS-stg.md`, reload inventory, and deploy agents.
2. **Turn on optional integrations one at a time** in `sentinel.env`:
   - `SENTINEL_SSO_ENABLED=true` -> Jira / GitHub (`issues:`) -> Dynatrace -> Internal AI (`SENTINEL_AI_ALLOWED_HOSTS` must match the AI hostname!) -> ChatOps (`infra/pre-req/06-chatops/README.md`).
3. **Load test & 2-week soak:**
   - Run `backend/tools/loadgen.py` (~50 GB logs/day + 1,000-host scale) and Playwright suite (`npx playwright test --trace off` against staging copy).
   - Watch **Platform health** for 2 weeks: no unexplained job failures, no store gaps, and Home/Apps/Logs load under 2 seconds.

---

## Stage 5 (Easy Win 5): Production Cutover & Hypercare

1. **ServiceNow Change Request approved.** Prepare `C:\work\sentinel-config\prod\sentinel.env` (`prod` URLs, PROD Safe in `secrets.yaml`).
2. **Enforce PROD Startup Safety Checks** (verified in `backend/sentinel/main.py` `check_startup`):
   - `SENTINEL_ENVIRONMENT=prod`
   - `SENTINEL_DEMO_ENV=false`
   - `SENTINEL_DIRECTORY=ldap` *(refuses `fake`)*
   - `SENTINEL_SECRET_PROVIDER=ccp` *(refuses `env`)*
   - `SENTINEL_ADMIN_USERS=[]` & `SENTINEL_VIEWER_USERS=[]` *(not a startup check: `setup-check` flags `dev`/`admin` left there)*
   - `SENTINEL_SSH_KNOWN_HOSTS=C:\sentinel\config\known_hosts` (file exists)
   - `SENTINEL_TLS_CERTFILE` & `_KEYFILE` valid paths
   - `session-signing-key` in CyberArk `>= 32` chars
3. **Generate `PORTS-prod.md`** & verify all firewall flows -> install ClickHouse on PROD RHEL VMs -> deploy the **exact same verified bundle** that passed STG onto PROD VM 1 (`site1`) then VM 2 (`site2`).
4. **Gate Go-Live:** Run `setup-check --fetch`, `doctor`, `smoke --url https://<prod-url>`, and attach `readiness --markdown` output to the release record.
5. **Conservative PROD Agent Rollout:**
   - **Wave 1:** `10` hosts on 1 app -> wait 24h (watch host CPU/memory & VictoriaMetrics).
   - **Wave 2:** `10%` of hosts -> wait 24h.
   - **Wave 3+:** waves of `~200` hosts + K8s collectors + Avi syslog (`rollback.yml` / Windows rollback ready if needed).
6. **Post Go-Live:** Run `npx playwright test --project=prod` (`prod-readonly.spec.ts` — read-only), complete 30-min handover walkthrough with On-Call (`Home`, `Problems`, `Approvals`, `Fix actions`), and monitor **Platform health** daily for 1 week of hypercare.
7. Finish ticking every item in [go-live-checklist.md](go-live-checklist.md).

---

## Stage 6: Day-2 Upgrades, Rollback, Conjur & Traps Reference

### Zero-drama upgrades & instant rollback
To ship a newer verified bundle to STG or PROD servers:
```powershell
cd C:\install\sentinel-<new-ver>
.\pre-req\01-windows-services\upgrade.ps1
# If smoke fails, restore C:\sentinel\previous immediately:
.\pre-req\01-windows-services\upgrade.ps1 -Rollback
```

### Future CyberArk Conjur Switch (`Task 18`)
When Conjur is provisioned, test `SENTINEL_SECRET_PROVIDER=conjur` (`conjur_url`, `conjur_account`, `conjur_authn_login`, `conjur_api_key` in `config.py`) in STG first using `backend/sentinel/secrets/conjur.py`, then promote to PROD.

### Quick Reference: 11 Traps Already Solved (Avoid Repeating Them)

| # | Trap | Rule to Remember |
| --- | --- | --- |
| 1 | Working in `OneDrive\` | Always run & store on HVD #2 under `C:\work\...` |
| 2 | Excluding `logs` during copy | Never use `/XD logs`; use full paths `/XD "$src\backend\.venv" ...` so `LogsView.tsx` & `backend\sentinel\logs` stay intact |
| 3 | Editing endpoints inside code repo on HVD #2 | Keep endpoints/inventory in `C:\work\sentinel-config` so code drops never overwrite them |
| 4 | Running `setup-check` plain from repo | Always export `$env:SENTINEL_CONFIG_FILE`, `SENTINEL_INVENTORY_DIR`, `SENTINEL_SECRETS_FILE` first (clear them before `pytest`) |
| 5 | `install.ps1` template copy on fresh VM | Pre-copy filled `sentinel.env` -> `C:\sentinel\config\sentinel.env` before running `install.ps1` |
| 6 | Wrong Python / missing PyInstaller | Windows VMs require exact Python `3.12` (`C:\Program Files\Python312\python.exe`); build box needs `pip install pyinstaller` |
| 7 | Overwriting `infra\deploy\PORTS.md` | Write live tables with `\| Out-File -Encoding utf8 PORTS-stg.md` (`ports` now lists the DB, ClickHouse/Keeper and CCP flows; add only ClickHouse `9440` by hand) |
| 8 | Avi checking `GET /api/health` | Point Avi at **`GET /livez`** (or `/readyz` / `/api/ping`); `/api/health` returns `401` unauthenticated |
| 9 | Running `alembic upgrade head` without env loaded | Fixed in code: `alembic` now reads `SENTINEL_CONFIG_FILE` (default `C:\sentinel\config\sentinel.env`) by itself; on HVD #2 set `$env:SENTINEL_CONFIG_FILE` first |
| 10 | Missing `--app` on `agents waves` or bare DB SSL | Always pass `--app <app>`; include `&sslrootcert=C:/sentinel/certs/corp-ca.pem` in `SENTINEL_DATABASE_URL` |
| 11 | Changing Safe names after the first install | Servers read `C:\sentinel\config\secrets.yaml`, which `install.ps1` and upgrades never overwrite: copy your edited `secrets.yaml` to that path on each VM |
