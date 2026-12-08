# SENTINEL go-live: the simple task list (staging first, then production)

Written 2026-12-08 for Praveen. Every file path, line number, key, command and port below was checked against the code in `SENTINEL-Personal` on that date. Nothing in the code was changed.

**What was checked, and how**

| Check | Result |
| --- | --- |
| Backend tests (`pytest`) | 693 passed, 2 skipped |
| Frontend tests (`vitest`), type check, build | 137 passed, `tsc` clean, build clean |
| Probe tests | 17 passed |
| `setup-check` on the shipped `config/sentinel.env` | 25 settings, 6 files, 115 inventory items still to fill (expected: they are placeholders) |
| Rehearsal of the "first win" (Part B, Level 1) with a fake SonarQube, real VictoriaMetrics 1.101.0 and PostgreSQL 16 | SonarQube turned **healthy** on both PROD and STG once its VIP, DB and NAS parts were switched off |

How to read each task:

- **Do** = what to do. **File** = exact file and line. **Run** = exact command. **Check** = how you know it worked. **If it fails** = what to do next.
- 🟢 **You alone** = you can do it today. 🟠 **Needs: <team>** = raise a request to that team first.
- Commands are for **Windows PowerShell**. Copy them exactly. Text in `<angle brackets>` is something you replace.

---

## Part A. Moving SENTINEL-Personal to the second HVD (my recommendation)

### A1. One rule: split "code" from "your real settings"

Keep two folders on the HVD:

| Folder | What is in it | Who changes it |
| --- | --- | --- |
| `C:\work\SENTINEL-Personal` | The code. A copy of this PC's folder. | Only replaced by a fresh copy from this PC. Never edit it on the HVD. |
| `C:\work\sentinel-config` | Your real settings: env files, real inventory (`apps\`, `hosts\`, `shared.yaml`), `secrets.yaml`, CA file, local test secrets. | Only edited on the HVD. Never copied back to this PC. |

Why: SENTINEL already reads every real value from paths you choose (`SENTINEL_CONFIG_FILE`, `SENTINEL_INVENTORY_DIR`, `SENTINEL_SECRETS_FILE`, `SENTINEL_LOCAL_SECRETS_FILE`). So a new code copy can replace the whole code folder and can never overwrite a real endpoint. It is also the same split the servers use (`C:\sentinel\current` is code, `C:\sentinel\config` and `C:\sentinel\inventory` are yours).

### A2. Which machine is the master

- **This PC is the master for code.** Claude and Antigravity edit code here, and the tests run here.
- **The HVD is the master for real settings.** Real host names, URLs and tokens stay on the HVD (and later on the servers). They never come back to this PC or to OneDrive.
- Code only moves one way: this PC to the HVD, as a dated zip. There is no git anywhere in this.

### A3. What to copy and what to leave out

Copy the whole `SENTINEL-Personal` folder **except**:

| Leave out | Why |
| --- | --- |
| `backend\.venv\` | Holds full paths of this PC's Python. It breaks on another machine. Rebuild it (A5). |
| `frontend\node_modules\` | Big, and rebuilt in two minutes by `npm ci`. |
| `frontend\dist\`, `frontend\test-results\`, `dist-bundle\` | Build output. |
| `*.db` (for example `backend\sentinel_dev.db`), `__pycache__\`, `.pytest_cache\`, `backend\sentinel.egg-info\` | Local caches and the local demo database. |
| `config\secrets.local.env` | Local secrets file. Today it only holds `FILL-` values (checked: 57 keys, 0 real values), but never move a secrets file between machines. |

Good to know: `backend\sentinel.env` is a stray copy of `config\sentinel.env` with `SENTINEL_ENVIRONMENT=staging`. Nothing reads it unless you point at it. Ignore it.

### A4. How to make the zip on this PC (no git)

Run in PowerShell on this PC. It makes a clean dated copy first, then zips it:

```powershell
$d = Get-Date -Format yyyy-MM-dd
$src = "C:\Users\sspra\OneDrive\Desktop\iosph2\SENTINEL-Personal"
$tmp = "C:\Temp\SENTINEL-Personal-$d"
robocopy $src $tmp /E /XD "$src\backend\.venv" "$src\frontend\node_modules" "$src\frontend\dist" "$src\frontend\test-results" "$src\dist-bundle" __pycache__ .pytest_cache sentinel.egg-info /XF *.db *.sqlite secrets.local.env /R:1 /W:1
Compress-Archive -Path $tmp -DestinationPath "C:\Temp\SENTINEL-Personal-$d.zip"
```

- Use **full paths** after `/XD` for `.venv`, `node_modules` and `dist`. Do not write just `inventory` or `dist`: there is a code folder called `backend\sentinel\inventory` that a short name would skip.
- **Check:** robocopy prints a summary; "FAILED" must be 0. The zip is in `C:\Temp`.
- Move the zip to the HVD the way your company allows (see risk R1 at the end).

On the HVD, each new version: unzip to `C:\work\SENTINEL-Personal-<date>`, rename the old `C:\work\SENTINEL-Personal` to `...-old`, rename the new one to `C:\work\SENTINEL-Personal`, then redo A5 step 3 and 4 (venv and `npm ci`). Your `C:\work\sentinel-config` is untouched. Keep the last two zips so you can go back.

### A5. Install on the HVD (once)

1. 🟢 **Python 3.12** for all users at `C:\Program Files\Python312\python.exe`. Use 3.12, not 3.13: `install.ps1` on the servers refuses anything but 3.12 (`infra/pre-req/01-windows-services/install.ps1` line 45), and `infra/deploy/versions.json` pins 3.12.10. Tick "Add to PATH".
2. 🟢 **Node.js 22 LTS (22.13 or newer) or 24 LTS**. Checked from the installed packages: vitest 5 needs `^22.12 || ^24`, jsdom 29 needs `^22.13 || >=24`. Node 20 is too old for the tests.
3. 🟠 **Needs: desktop/tools team** if the HVD cannot reach pypi.org and npmjs.org: ask for the internal Artifactory mirror for pip and npm, then run `pip config set global.index-url <mirror>` and `npm config set registry <mirror>`.
4. Do not put the folder inside OneDrive. Use `C:\work`. Long `node_modules` paths and OneDrive file locks cause errors.

Then:

```powershell
cd C:\work\SENTINEL-Personal\backend
& "C:\Program Files\Python312\python.exe" -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
cd C:\work\SENTINEL-Personal\frontend
npm ci
```

**Check:** both finish with no red "ERROR". Then the tests (optional but good):

```powershell
cd C:\work\SENTINEL-Personal\backend
.\.venv\Scripts\python.exe -m pytest -q          # expect: 693 passed, 2 skipped
cd ..\frontend
npx vitest run                                    # expect: 137 passed
```

**If it fails:** a `pip` error about a package means the mirror is not set (step 3). A `node` "engine" error means Node is too old (step 2).

### A6. Endpoints and secrets on the HVD

- Real URLs and host names go **only** into files under `C:\work\sentinel-config`.
- On the HVD you may use `SENTINEL_SECRET_PROVIDER=env` with a **read-only, staging-only** token in `C:\work\sentinel-config\secrets.local.env`. The code allows `env` only when `SENTINEL_ENVIRONMENT=staging` (`backend/sentinel/secrets/env.py`). Delete the token from the file when Level 1 is done.
- On every server (staging and production) use CyberArk: `SENTINEL_SECRET_PROVIDER=ccp`. Production refuses `env` at start-up (`backend/sentinel/main.py`, `check_startup`).
- `sentinel.env` only ever holds **names** of secrets (the lines ending in `_SECRET`), never the values.

---

## Part B. The task list

The order is: quickest thing you can see working first, then the bigger pieces.

| Level | Goal | Who | Rough time |
| --- | --- | --- | --- |
| 0 | SENTINEL runs on the HVD with sample data | You alone | 30 minutes |
| 1 | One real app (SonarQube) shows green on the HVD, read-only | You + DBA for one small database | 1 day |
| 2 | SENTINEL installed on the 2 staging Windows VMs, one app green | You + 6 teams | 1 to 3 weeks (waiting on requests) |
| 3 | Staging proven: agents, logs, LDAP, ServiceNow, failover, backups | You + app owners | 2 weeks soak |
| 4 | Production | You + change board | 1 to 2 weeks |

Raise every 🟠 request of Level 2 (Task 2.1) **on day 1**, even while you work on Level 0 and 1. Those requests are the slow part.

---

### Level 0: SENTINEL runs on the HVD (sample data)

#### Task 0.1 🟢 Start the demo copy

- **Do:** start the API and UI with the built-in demo settings.
- **Run:**
  ```powershell
  cd C:\work\SENTINEL-Personal
  .\start-dev.ps1
  ```
- **Check:** two new PowerShell windows open. The browser opens `http://localhost:5173`. Sign in as `dev` with any password. Pick **DEMO** in the header: every page has sample data.
- **If it fails:**
  - "running scripts is disabled": run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
  - The API window shows `.venv\Scripts\python.exe` not found: do Part A5 first.
  - Port 8000 or 5173 busy: stop the old windows (see `docs/rollout/cli-debug-guide.md` section 2).
- **Note:** this uses SQLite and the fake sign-in. It is only for looking at the screens. The background worker does **not** collect real data on SQLite (see Level 1).

---

### Level 1: one real app goes green on the HVD (read-only, staging rules)

Pilot app: **SonarQube** (small: 6 servers, its own API, read-only token). Any small app you own works the same way; avoid Jenkins first (258 expected hosts).

What this level does: SENTINEL on the HVD calls SonarQube's URL and API every minute, stores the numbers in a local VictoriaMetrics, and shows SonarQube healthy. It does not install anything on SonarQube's servers.

#### Task 1.1 🟠 Needs: DBA — one small PostgreSQL database

- **Why:** the worker only runs its jobs when it holds a PostgreSQL lock (`backend/sentinel/worker.py`, class `LeaderLock`, `pg_try_advisory_lock`). On SQLite it never runs them, so no data is collected. This was proven in the rehearsal.
- **Do:** ask the DBA team for a database `sentinel_hvd` on the staging PostgreSQL 16 (already ordered), user `sentinel_hvd`, and port 5432 open from the HVD. (If your company allows PostgreSQL 16 installed on the HVD itself, that also works.)
- **Check:** you have host, database name, user and password.

#### Task 1.2 🟢 Get two small files

- **VictoriaMetrics** for Windows, version **v1.101.0** (`victoria-metrics-windows-amd64-v1.101.0.zip`), from the internal mirror of the GitHub release. Unzip `victoria-metrics-windows-amd64-prod.exe` into `C:\work\tools\`.
  - **Check:** `Get-FileHash` of the zip must equal `13b3720090524a38fcc38f81c14ed69d9b89fe33c085fb6ebe056aa08a500a3a` (from `infra/deploy/versions.json`).
- **Company root CA** as a Base-64 `.pem` file, saved as `C:\work\sentinel-config\corp-ca.pem` (ask the PKI team, or export it from the Windows certificate store as "Base-64 encoded X.509"). Without it, Python cannot trust `https://` internal sites.

#### Task 1.3 🟠 Needs: SonarQube admin (that may be you) — a read-only token

- **Do:** create a SonarQube user token with read rights only.
- **File:** create `C:\work\sentinel-config\secrets.local.env` with these lines:
  ```
  SENTINEL_SECRET_SONARQUBE_TOKEN=<the token>
  SENTINEL_SECRET_POSTGRES_PASSWORD=<the sentinel_hvd password>
  SENTINEL_SECRET_SESSION_SIGNING_KEY=<any random text of 32 or more characters>
  ```
  The name rule (checked in `backend/sentinel/secrets/env.py`): `SENTINEL_SECRET_` + the CyberArk object name in capitals, with `-` turned into `_`.

#### Task 1.4 🟢 Copy and fill the inventory

- **Do:** copy `C:\work\SENTINEL-Personal\inventory` to `C:\work\sentinel-config\inventory`. Edit only the copy.
- **File `inventory\apps\sonarqube.yaml`** (line numbers checked):
  - line 17: `hosts: ["https://sonarqube.example.internal"]` → your production SonarQube URL.
  - line 55: `hosts: ["https://sonarqube-stg.example.internal"]` → your staging SonarQube URL.
  - lines 4, 5, 15: `owner_group:` and `snow_ci:` → your real team and ServiceNow CI names (setup-check does not catch these).
  - For now switch off the parts that have no data source yet: add a line `    enabled: false` right under `  - id: vip` (line 20), under `  - id: db` (line 29) and under `  - id: nas` (line 40). Keep the 4 spaces in front.
- **File `inventory\hosts\sonarqube.ini`:** replace every `*.example.internal` on lines 9-12, 16, 19, 22 and 26 with the real server names. The counts must match `expected_count` in the YAML (2 app nodes, 3 search nodes, 1 staging node), or change `expected_count`.
- **Every other app:** in `inventory\apps\<app>.yaml`, line 9, change `enabled: true` to `enabled: false`. Do not touch `_TEMPLATE.yaml`.
- **File `inventory\shared.yaml`:** line 75 `host: ldap.corp.example.internal` → your AD host, lines 78-79 `bind_dn` and `base_dn` → yours (note: setup-check does **not** flag `DC=example`), line 87 `metadata_url` → your ADFS metadata URL or leave it. Optional for Level 1.

#### Task 1.5 🟢 Write the HVD settings file

- **File:** create `C:\work\sentinel-config\hvd-stg.env` with exactly this (replace the `<...>` parts):
  ```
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
- **Why these lines:**
  - `SENTINEL_INVENTORY_DEFAULT_ENV=prod`: items with no `env:` in the YAML (the production URL) are shown under PROD. Without it, a staging install shows the production URL under STG (`backend/sentinel/main.py` line 265).
  - `SENTINEL_VICTORIA_LISTEN=127.0.0.1:8428`: the default `:8428` would listen on every network card of the HVD.
  - `SENTINEL_VICTORIA_PASSWORD_SECRET=` (empty): no password on the local VictoriaMetrics.

#### Task 1.6 🟢 Check the settings, create the tables, start

Open PowerShell. First load the settings into this window (same thing `install.ps1` does at lines 100-107; needed because `alembic` and the secrets file are read from the window, not from the file):

```powershell
$cfg = "C:\work\sentinel-config\hvd-stg.env"
Get-Content $cfg | ForEach-Object { $t = $_.Trim(); if ($t -and -not $t.StartsWith("#") -and $t.Contains("=")) { $k, $v = $t.Split("=", 2); [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim().Trim('"').Trim("'"), "Process") } }
$env:SENTINEL_CONFIG_FILE = $cfg
cd C:\work\SENTINEL-Personal\backend
.\.venv\Scripts\python.exe -m sentinel.cli inventory check C:\work\sentinel-config\inventory
.\.venv\Scripts\python.exe -m sentinel.cli setup-check --fetch
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\sentinel-launch.exe --env $cfg all --host 127.0.0.1 --port 8000
```

In a second PowerShell window: `cd C:\work\SENTINEL-Personal\frontend; npm run dev`.

- **Check:**
  - `inventory check` prints one line per app with no error, and `sonarqube: ... off=comp:vip,comp:db,comp:nas`; every other app shows `off=app:<name>`.
  - `setup-check` will still list `SENTINEL_CLICKHOUSE_NODES: not set` and many optional items. That is expected here. It must **not** say `'sonarqube-token' ... could not be read`. (It does list the tokens of the switched-off apps; ignore those.)
  - `alembic` ends with `Running upgrade ... 0025_db_queries_and_saved_searches`.
  - `sentinel-launch` prints `skipped gateway (program not found ...)`, then `started victoriametrics`, `started api`, `started worker`.
  - After 2 minutes, open `http://localhost:5173`, sign in as `dev`, PROD and STG: **SonarQube is green** (rehearsal: "healthy 1, disabled 3"). Data readiness shows "URL checks: ok" for SonarQube.
- **If it fails:**
  - `alembic` tries `localhost:5432` with user `sentinel`: the first PowerShell line was not run in this window. `alembic` only reads `SENTINEL_DATABASE_URL` from the window (`backend/migrations/env.py` line 14).
  - "root certificate file does not exist" or "certificate verify failed": the CA file path is wrong (Task 1.2).
  - SonarQube red with `url_up 0`: the HVD cannot reach the URL. Try `Test-NetConnection <sonar-host> -Port 443`. If it fails, 🟠 **Needs: firewall team** (HVD → SonarQube 443).
  - After you edit a YAML file while SENTINEL runs: the worker picks it up by itself, but the screens only after **Inventory → Reload** (admin) or a restart of `sentinel-launch`. Seen in the rehearsal.
  - Data readiness may show "Database receivers: secret 'aquasec-db-readonly' cannot be read" on SonarQube. That is a small display bug (it names another app's secret). Ignore it at this level.

**Done when:** SonarQube is green on PROD and STG on the HVD. That is your first visible win. Stop with Ctrl+C in both windows.

---

### Level 2: install SENTINEL on the staging servers

#### Task 2.1 🟠 Raise every request on day 1

| Request | Team | What to ask for (source in the code) |
| --- | --- | --- |
| Servers | Server team | 2 Windows VMs (site1, site2), 2 RHEL 9 VMs for ClickHouse (8 vCPU, 32 GB, 1 TB), 1 RHEL VM for Keeper (2 vCPU, 4 GB). Staging can be smaller. (`docs/rollout/go-live-checklist.md` Task 1) |
| Python 3.12 | Server team | On both Windows VMs, all users, at `C:\Program Files\Python312\python.exe` (`install.ps1` line 23). PostgreSQL 16 client tools too (for `pg_dump` backups, `SENTINEL_PG_DUMP_BIN`). |
| Database | DBA | PostgreSQL 16 database `sentinel`, user `sentinel`, TLS on. |
| Load balancer | Network (Avi) | UI VIP 443 → both VMs 8443, health monitor **`GET /livez`** (not `/api/health`, see C1). Ingest VIP 4318 → both VMs 4318, **TCP** health monitor, SSL to the backend. Avi syslog → gateway TCP 5514. |
| Certificates | PKI | Server certificate for the SENTINEL URL, the ingest VIP, both Windows VMs and both ClickHouse nodes. The CA chain as `corp-ca.pem`. |
| CyberArk | CyberArk team | AppID + Safe for SENTINEL staging (and later prod), CCP client certificate for each Windows VM and each ClickHouse VM, one object per name in `config/secrets.yaml`, and an agent AppID/Safe with the ingest token (`SENTINEL-INGEST-TOKEN`). |
| AD | AD team | Groups `sentinel-viewers`, `sentinel-operators`, `sentinel-managers`, `sentinel-admins`; read-only bind account `svc-sentinel-mon` (secret `ldap-monitor-password`). |
| Service accounts | App owners | Read-only API token for each app; read-only DB login per monitored database (`<app>-db-readonly`); Avi read-only user (`avi-user`/`avi-password`, and `avi-readonly` used by the app YAMLs). |
| NAS | Storage | A share for `SENTINEL_ARCHIVE_DIR` writable by both VMs' computer accounts (SYSTEM). |
| Firewall | Firewall team | The flows from Task 2.6 (generate them, do not use the shipped `PORTS.md`). |

**Check:** you have a ticket number for each row.

#### Task 2.2 🟢 Fill `sentinel.env` for staging

- **Do:** copy `C:\work\SENTINEL-Personal\config\sentinel.env.example` to `C:\work\sentinel-config\stg\sentinel.env` and fill it. This file later goes to `C:\sentinel\config\sentinel.env` on both staging VMs.
- **File:** line numbers below are for `sentinel.env.example` (the `config\sentinel.env` file has the same keys 2 lines lower). Checked on 2026-12-08:

| Line | Key | Put |
| --- | --- | --- |
| 11 | `SENTINEL_ENVIRONMENT` | `staging` |
| 15 | `SENTINEL_ENVIRONMENTS` | `["prod","staging"]` if the staging install should also show prod apps, else leave `[]` |
| 17 | `SENTINEL_DEMO_ENV` | `false` (or `true` on staging only, for the DEMO button) |
| 20 | `# SENTINEL_INVENTORY_DEFAULT_ENV` | remove the `#` and set `prod` (see Task 1.5 why) |
| 22 | `SENTINEL_SITE` | `site1` on VM 1, `site2` on VM 2 |
| 24 | `SENTINEL_PUBLIC_URL` | the staging Avi URL |
| 29 | `SENTINEL_FORWARDED_ALLOW_IPS` | the Avi Service Engine IPs |
| 33 | `SENTINEL_SECRETS_FILE` | change to `C:\sentinel\config\secrets.yaml` (see R4: the default path is replaced on every upgrade) |
| 46 | `SENTINEL_ARCHIVE_DIR` | `\\<nas>\sentinel` |
| 55 | `SENTINEL_DATABASE_URL` | `postgresql+psycopg://sentinel@<pg-host>:5432/sentinel?sslmode=verify-full&sslrootcert=C:/sentinel/certs/corp-ca.pem` (see R5) |
| 63 | `SENTINEL_VICTORIA_NODES` | `["https://<vm1>:8428","https://<vm2>:8428"]` |
| 69 | `SENTINEL_CLICKHOUSE_NODES` | `["https://<ch1>:8443","https://<ch2>:8443"]` |
| 81-82 | `SENTINEL_INGEST_VIP`, `SENTINEL_INGEST_FALLBACKS` | ingest VIP on 4318, each VM on 4318 |
| 92 | `SENTINEL_CCP_URL` | CyberArk CCP URL |
| 98-99 | `SENTINEL_CCP_DEFAULT_APP_ID`, `_SAFE` | SENTINEL staging AppID and Safe |
| 101-102 | `SENTINEL_AGENT_CCP_APP_ID`, `_SAFE` | the agents' AppID and Safe |
| 107-109 | `SENTINEL_LDAP_URL`, `_BASE_DN`, `_UPN_SUFFIX` | AD values |
| 113-114 | `SENTINEL_ADMIN_USERS`, `SENTINEL_VIEWER_USERS` | **`[]` and `[]`** (see R3) |
| 117 | `SENTINEL_LDAP_BIND_DN` | the bind account DN |
| 135, 138 | `SENTINEL_SERVICENOW_URL`, `SENTINEL_INTERNAL_ASSIGNMENT_GROUP` | ServiceNow staging instance and your group, or leave the URL empty to keep ITSM off for now |
| 161, 164 | `SENTINEL_AVI_URL`, `SENTINEL_NAS_REST_URL` | Avi controller, NAS REST URL (or empty to keep them off) |
| 174-175 | `SENTINEL_SMTP_HOST`, `SENTINEL_SMTP_FROM` | SMTP relay and sender |
| 194 | `SENTINEL_ONCALL_REGION` | for example `Asia/Kolkata` |
| 200 | `SENTINEL_NTP_SERVER` | site NTP server |
| 208 | `SENTINEL_JENKINS_URL` | Jenkins for fix actions |

  Keep `SENTINEL_SECRET_PROVIDER=ccp` (line 91) and `SENTINEL_DIRECTORY=ldap` (line 106). Leave SSO, Jira, GitHub, Dynatrace, AI and ChatOps empty or `false` for now.
- **Check:** see Task 2.5.

#### Task 2.3 🟢 Fill `secrets.yaml`

- **File:** copy `C:\work\SENTINEL-Personal\config\secrets.yaml` to `C:\work\sentinel-config\stg\secrets.yaml`. In every entry change `app_id: SENTINEL` and `safe: SENTINEL-PROD` to your staging AppID and Safe (the shipped file says `-PROD` everywhere, also for staging). Change `object:` only if your CyberArk object name differs.
- **Check:** every object exists in CyberArk (Task 2.5 `--fetch` proves it).

#### Task 2.4 🟢 Real inventory for the staging install

- **Do:** start from your Level 1 inventory. For staging, fill the staging parts of the pilot app (line 55 URL, `[stg-nodes]` hosts) and switch on `vip`, `db` and `nas` only once Avi, the DB login and the NAS are ready.
- **Check:** `inventory check` passes (Task 2.5).

#### Task 2.5 🟢 Check everything on the HVD before you touch a server

```powershell
cd C:\work\SENTINEL-Personal\backend
$env:SENTINEL_CONFIG_FILE   = "C:\work\sentinel-config\stg\sentinel.env"
$env:SENTINEL_INVENTORY_DIR = "C:\work\sentinel-config\inventory"
$env:SENTINEL_SECRETS_FILE  = "C:\work\sentinel-config\stg\secrets.yaml"
.\.venv\Scripts\python.exe -m sentinel.cli inventory check C:\work\sentinel-config\inventory
.\.venv\Scripts\python.exe -m sentinel.cli setup-check
```

- **Check:** the "Settings (sentinel.env)" part lists no `FILL` line. "Files: file not found: C:\sentinel\certs\..." lines are expected on the HVD (the files live on the servers). The last line counts what is left.
- **If it fails:** each line says `file:line`. Fix that line and run again.

#### Task 2.6 🟢 Make the firewall list (do not use the shipped one)

`infra/deploy/PORTS.md` in the code was made from the **test** settings (it says `localhost`, ports 8123/8124/8429 and example hosts). A test (`backend/tests/test_flows.py`) checks it, so do not overwrite it.

```powershell
cd C:\work\SENTINEL-Personal\backend
# same 3 $env: lines as Task 2.5
.\.venv\Scripts\python.exe -m sentinel.cli ports | Out-File -Encoding utf8 C:\work\sentinel-config\stg\PORTS-stg.md
```

- Use `| Out-File -Encoding utf8`, not `>`: in Windows PowerShell 5.1, `>` writes UTF-16 and the table looks broken.
- **Add by hand** (the generator does not list them; checked in `backend/sentinel/flows.py` and `infra/pre-req/03-clickhouse-rhel/`):
  - gateway (both VMs) → each monitored database host, on the `port:` in the app YAML (5432 for SonarQube);
  - between ch1, ch2 and Keeper: 9440 (ClickHouse TLS native), 9281 (Keeper client TLS), 9234 (Keeper raft), 9009 (replica data copy, the ClickHouse default since no other port is set);
  - each agent host → CyberArk CCP 443 (agents read the ingest token themselves);
  - remove the lines with `example.internal`: `ports` still lists switched-off apps.
- **Check:** every host in the file is a real name. Send it with the firewall request.

#### Task 2.7 🟠 Needs: build machine with internet or the Artifactory mirror — build the offline bundle

```powershell
cd C:\work\SENTINEL-Personal\backend
.\.venv\Scripts\python.exe -m pip install pyinstaller      # needed once (builds sentinel-probe.exe)
cd C:\work\SENTINEL-Personal
.\infra\deploy\build-bundle.ps1 -OutDir C:\work\dist-bundle -Version 1.0.0
```

- If GitHub is blocked, set `$env:SENTINEL_DOWNLOAD_MIRROR = "<mirror base URL>"` first (the script then reads `<mirror>/otelcol/...`, `/winsw/...`, `/victoriametrics/...`).
- **Check:** `C:\work\dist-bundle\sentinel-1.0.0-win-offline.zip` exists. A "SHA-256 mismatch" stop is a safety check, not a bug: compare with the project's published checksum.
- Before the first **production** build, compare each `sha256` in `infra/deploy/versions.json` with the checksums the projects publish (`docs/rollout/go-live-checklist.md` Task 6).

#### Task 2.8 🟠 Needs: Linux team — ClickHouse on the 3 RHEL VMs

- **File:** `infra/pre-req/03-clickhouse-rhel/clickhouse.env.example` → `/etc/sentinel/clickhouse.env` on each VM. Line 3 `ROLE` (`replica` or `keeper`), line 4 `REPLICA_NAME` (`ch1`/`ch2`), lines 5-7 the three FQDNs, lines 8-10 the CCP URL, AppID and Safe (same as `sentinel.env` lines 92, 98, 99 of the example), line 16 `NAS_MOUNT`.
- **Run:** as root, Keeper VM first, then ch1, then ch2: `install-rhel.sh` (from the bundle's `pre-req/03-clickhouse-rhel/`).
- **Check:** both replicas see each other and the `otel_logs` table exists (`docs/rollout/go-live-checklist.md` Task 7). Port 8443 answers with the company certificate.

#### Task 2.9 🟢 Install on staging VM 1, then VM 2

On each VM, as Administrator:

1. Put the certificates in `C:\sentinel\certs\` with these exact names: `sentinel.pem`, `sentinel.key`, `corp-ca.pem`, `ccp-client.pem`, `ccp-client.key` (the names in `sentinel.env` lines 25-27 and 93-95). Ignore `C:\ProgramData\SENTINEL\certs` in `infra/pre-req/05-certs-and-iis/README.md` (see C5).
2. Create `C:\sentinel\config\known_hosts` (SSH fix actions; an empty file is fine to start).
3. Copy your `stg\sentinel.env` to `C:\sentinel\config\sentinel.env` and `stg\secrets.yaml` to `C:\sentinel\config\secrets.yaml`. On VM 2 change only `SENTINEL_SITE=site2`.
4. Copy your inventory folder to `C:\sentinel\inventory\` (`install.ps1` only warns if it is empty; it does not copy it for you).
5. Unzip the bundle to `C:\install\sentinel-1.0.0` and run:
   ```powershell
   cd C:\install\sentinel-1.0.0\sentinel-1.0.0
   .\pre-req\01-windows-services\install.ps1
   ```
   (On VM 2 you may add `-SkipMigrations`.)
- **Check:** the script ends with `SENTINEL installed in C:\sentinel\current.` and runs `doctor`. Then:
  ```powershell
  .\pre-req\01-windows-services\sentinel.ps1 status
  cd C:\sentinel\current\backend
  $env:SENTINEL_CONFIG_FILE = "C:\sentinel\config\sentinel.env"
  ..\venv\Scripts\python.exe -m sentinel.cli setup-check --fetch
  ..\venv\Scripts\python.exe -m sentinel.cli doctor
  ..\venv\Scripts\python.exe -m sentinel.cli smoke --url https://<staging-url>
  ```
  All four services `Running`; `setup-check --fetch` shows no secret it cannot read for the parts you switched on; `doctor` green; `smoke` all OK.
- **If it fails:**
  - "Python 3.12 not found": Task 2.1 server row.
  - "Setup check found blanks": fix each listed line; do not use `-Force` unless you know why.
  - A service does not start: read `C:\sentinel\logs\<service>.err.log`, or run `sentinel.ps1 logs`.
  - `sentinel.ps1 status` says "API health: no answer ... 401": that is normal (C2), the API is up.
  - Run migrations by hand only after loading the env file into the window (the loader line in Task 1.6 with `$cfg = "C:\sentinel\config\sentinel.env"`), or simply re-run `install.ps1`. A bare `alembic upgrade head` goes to `localhost` (C3).

#### Task 2.10 🟢 First staging win

- **Check:** open the staging URL, sign in with your AD account (you must be in `sentinel-admins`). The pilot app is green on STG. **Data readiness** shows "URL checks: ok" and "App API (pack): ok" for it.

---

### Level 3: prove staging

Follow `docs/rollout/go-live-checklist.md` Phase B Task 9 and Phase C. The simple order:

1. 🟠 **Agents on 5-10 pilot hosts** (Needs: server owners, CyberArk client cert per host).
   ```powershell
   cd C:\sentinel\current\backend
   ..\venv\Scripts\python.exe -m sentinel.cli agents waves --app sonarqube --size 10%
   ..\venv\Scripts\python.exe -m sentinel.cli agents render --os linux --out D:\rendered --hosts <host1> <host2>
   ```
   Then roll out with `pre-req/02-agent-and-probe/` (Ansible `site.yml` for Linux, `windows\Invoke-Wave.ps1` for Windows; full steps in its README sections 3 and 4). **Check:** Collectors & agents shows the hosts as reporting.
2. Switch on `db`, `vip`, `nas` in the pilot YAML once their logins/Avi/NAS are ready. Click **Inventory → Reload**. **Check:** each turns green, not "no data".
3. Logs: point Avi syslog at the gateway 5514, send a test log line with a fake password and check it shows redacted (`config/redaction.yaml`).
4. Sign-in test: one user from each of the 4 AD groups; a user in no group is refused.
5. ServiceNow (if switched on): changes show; one test approval by an operator then a different manager makes exactly two linked incidents.
6. Failover: stop VM 1 services (`sentinel.ps1 stop`); the URL still works through Avi. Start them again.
7. Backup drill: restore PostgreSQL into an empty database and one VictoriaMetrics backup; write the times in `docs/rollout/RUNBOOK.md`.
8. Add the other apps 2 or 3 at a time (fill, `enabled: true`, `inventory check`, Reload), then soak for two weeks (`go-live-checklist.md` Task 14).

---

### Level 4: production

1. Same bundle that passed staging. Same steps as Level 2 with production servers, `SENTINEL_ENVIRONMENT=prod`, the PROD Safe in `secrets.yaml`, `SENTINEL_DEMO_ENV=false`, `SENTINEL_DIRECTORY=ldap`, `SENTINEL_SECRET_PROVIDER=ccp`.
2. 🟠 **Needs: change board** (ServiceNow change request) before each production step.
3. Production refuses to start if any of these is wrong (`backend/sentinel/main.py`, `check_startup`, and `backend/sentinel/serve.py`): `env` secrets, `fake` sign-in, DEMO on, empty `SENTINEL_SSH_KNOWN_HOSTS`, AI host not in `SENTINEL_AI_ALLOWED_HOSTS`, manager/report emails without SMTP, `SENTINEL_TLS_CERTFILE`/`_KEYFILE` not set, session signing key (CyberArk object `session-signing-key`) missing or shorter than 32 characters.
4. Agents: 10 hosts, wait a day; 10%, wait a day; then waves of about 200.
5. Run `sentinel readiness --markdown` and attach it to the go-live record; walk the on-call team through Home, Problems, Approvals and Fix actions.

---

## Part C. Where the docs and the code disagree (found while checking)

Fix these in the docs before anyone follows them. I did not change any file.

| # | Doc says | Code does | Effect | Fix |
| --- | --- | --- | --- | --- |
| C1 | `docs/go-live-checklist.md` line 119 and `docs/easy-win-prod-stg-guide.md` Win 3 step 6: Avi health check `GET /api/health` | `/api/health` needs a signed-in user: returns **401** (tested) | Avi marks both VMs down and the site is dark | Use `GET /livez` (200 when the process runs) or `/api/ping`. `/readyz` also checks the DB and VictoriaMetrics. |
| C2 | `infra/pre-req/01-windows-services/sentinel.ps1` line 21 checks `/api/health` | same 401 | `status` always says "no answer" in yellow | Change to `/livez`. |
| C3 | `go-live-checklist.md` line 118, `docs/RUNBOOK.md` line 35, `docs/cli-debug-guide.md` line 124: run `alembic upgrade head` by hand | `backend/migrations/env.py` reads `SENTINEL_DATABASE_URL` only from the process, not from `sentinel.env`; otherwise `alembic.ini` points to `sentinel:sentinel@localhost` | Migration fails, or hits the wrong database | Load the env file first (Task 1.6 line) or re-run `install.ps1`. |
| C4 | `go-live-checklist.md` line 51: `ports > ..\infra\deploy\PORTS.md` | `backend/tests/test_flows.py` requires that file to match the test settings | Overwriting it breaks the test suite; `>` in PowerShell 5.1 writes UTF-16 | Write to a separate file with `Out-File -Encoding utf8` (Task 2.6). |
| C5 | `infra/pre-req/05-certs-and-iis/README.md` line 2: CA at `C:\ProgramData\SENTINEL\certs\corp-ca.pem` | `sentinel.env` uses `C:\sentinel\certs\...` on the server VMs | Files in the wrong folder; setup-check "file not found" | Use `C:\sentinel\certs` on the SENTINEL VMs. (`C:\ProgramData\SENTINEL\agent\` is right for agent hosts.) |
| C6 | `docs/RUNBOOK.md` lines 15, 34: `C:\Program Files\SENTINEL\current`; line 27: `upgrade.ps1 -EnvFile ...` | `install.ps1`/`upgrade.ps1` use `C:\sentinel\current`; `upgrade.ps1` has no `-EnvFile` parameter | Commands fail | `cd C:\sentinel\current\backend`; `upgrade.ps1` with no `-EnvFile`. |
| C7 | `docs/RUNBOOK.md` line 67: `sentinel.cli demo seed --backfill 7d --reset` | `demo seed` has only `--env-file` and `--reset` (`backend/sentinel/cli.py` lines 103-105) | "unrecognized arguments" | Drop `--backfill 7d`; the demo feed back-fills `SENTINEL_DEMO_BACKFILL_DAYS` (30) by itself. |
| C8 | `docs/cli-debug-guide.md` section 1 uses `backend/sentinel.dev.env` | That file has `SENTINEL_INVENTORY_DIR=../inventory-example`, a folder that no longer exists (moved to `fixtures/inventory-example`) | Laptop start with that file shows no apps | Change line 6 to `../fixtures/inventory-example` (or use `start-dev.ps1`). |
| C9 | `cli-debug-guide.md` line 33: the worker on the laptop runs "alerts, predictions, reports" | With SQLite the worker never gets its PostgreSQL lock, so leader jobs never run (tested) | Looks like it runs but collects nothing | Say "needs PostgreSQL". |
| C10 | `cli-debug-guide.md` line 15: ClickHouse port 8123 | Servers use HTTPS 8443 (`sentinel.env` line 71, `config.d/tls.xml`) | Wrong firewall port if copied | 8123 is only the laptop value. |
| C11 | `infra/deploy/PORTS.md` used as the firewall list (`go-live-checklist.md` line 8) | It is a test fixture with `localhost` and example hosts; the generator also misses DB, ClickHouse inter-node and agent→CCP flows | Firewall request incomplete | Task 2.6. |
| C12 | `inventory/shared.yaml` lines 78-79 `DC=corp,DC=example`; `owner_group`/`snow_ci` everywhere | `setup-check` only catches `FILL`, `example.internal`, `example.com`, `changeme` (`setup_check.py` line 19) | Fake values survive the "no gaps" check | Review those by eye. |

Also seen in code (not docs), worth a small fix later:
- Data readiness names another app's DB secret (`aquasec-db-readonly`) on SonarQube's "Database receivers" row.
- `setup-check --fetch` and `ports` still list secrets and URLs of apps switched off with `enabled: false`.
- After a YAML edit the API keeps the old inventory until **Inventory → Reload** or a restart (the worker reloads by itself).

A second guide, `docs/easy-win-prod-stg-guide.md`, was being written in the folder while I worked (18:39-18:42 UTC). It agrees with this list on most points; C1 (Avi `/api/health`) is wrong there too, and it suggests Jenkins as the pilot (very large) and the `SENTINEL-Personal\inventory` folder for real values (this list keeps them outside the code folder).

---

## Part D. Suggestions and risks

| # | Risk or suggestion | What to do |
| --- | --- | --- |
| R1 | Moving code from this PC (OneDrive) into a company HVD may be against your data-transfer rules. | Ask your security team which route is allowed (for example an internal file share). Longer term, an internal Bitbucket repo as the code master is the normal, auditable route; you said no git, so this is only a suggestion. |
| R2 | Real host names and tokens leaking back to this PC or OneDrive. | Never copy `C:\work\sentinel-config` off the HVD. Only code moves, and only PC → HVD. |
| R3 | `SENTINEL_ADMIN_USERS=["dev","admin"]` is in the shipped `sentinel.env`. The code gives **admin** to those user names even with real AD sign-in (`backend/sentinel/auth/roles.py` line 60). An AD account named `admin` or `dev` would become a SENTINEL admin. | Set `SENTINEL_ADMIN_USERS=[]` and `SENTINEL_VIEWER_USERS=[]` on every server; use AD groups only. |
| R4 | `SENTINEL_SECRETS_FILE` points to `C:\sentinel\current\config\secrets.yaml`, and `install.ps1` replaces `current` on every upgrade with the bundle's copy (which says `SENTINEL`/`SENTINEL-PROD`). | Keep your `secrets.yaml` in `C:\sentinel\config\` and set line 33 to that path, or edit `config\secrets.yaml` before building the bundle. |
| R5 | `SENTINEL_DATABASE_URL` uses `sslmode=verify-full` but names no CA file; the PostgreSQL driver then looks in the service account's profile, which is normally empty. | Add `&sslrootcert=C:/sentinel/certs/corp-ca.pem` to the URL. If `doctor` still shows a certificate error, ask the DBA which CA signed the DB certificate. |
| R6 | The ingest gateway has no HTTP health endpoint. | Use a TCP health monitor on 4318 for the ingest VIP. |
| R7 | Staging SENTINEL also polls the production URLs of every enabled app (the worker reads the whole inventory). That is read-only, but it is a second poller on production. | Fine with read-only tokens. If not wanted, give staging an inventory that has only the staging parts. |
| R8 | Too much at once. | One app to green, then 2-3 apps at a time. Optional features (SSO, Jira, GitHub, Dynatrace, AI, ChatOps) one by one, each after the base is stable. |
| R9 | The Java agent for tracing has `FILL` as its checksum in `versions.json`. | Expected: tracing is phase 2. `build-bundle.ps1` skips it and says so. |
| R10 | Many requests to other teams (Task 2.1) take weeks. | Raise them all on day 1 with the tables in this file. |
