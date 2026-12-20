# SENTINEL: start, stop and debug from the command line

PowerShell commands for running SENTINEL-Personal on a laptop (dev) or on the Windows VM (services).
Every command here was checked against `backend/sentinel/cli.py`, `backend/sentinel/launch.py`,
`backend/sentinel/serve.py`, `frontend/vite.config.ts` and `pre-req/01-windows-services/sentinel.ps1`.

Ports used below:

| Part | Port | Where it is set |
|---|---|---|
| API (dev, run by hand) | 8000 | the `--port` you pass; the UI proxies `/api` to 8000 unless `VITE_API_URL` says otherwise (`frontend/vite.config.ts`) |
| API (`sentinel-launch ... api`, services) | 8443 | default of `backend/sentinel/serve.py` |
| UI (Vite dev server) | 5173 | Vite default |
| VictoriaMetrics | 8428 | `SENTINEL_VICTORIA_NODES` |
| ClickHouse | 8443 (HTTPS on servers; 8123 dev) | `SENTINEL_CLICKHOUSE_NODES` |

---

## 1. Laptop: start everything (no real servers needed)

`backend/sentinel.dev.env` uses the fake directory (sign in as `dev` with any password),
SQLite, the example inventory and the DEMO environment. Run each part in its own terminal so
you can read its output and stop it on its own.

```powershell
# Terminal 1: API on :8000, reloads when you save a .py file
cd SENTINEL-Personal\backend
$env:SENTINEL_CONFIG_FILE = "sentinel.dev.env"
.\.venv\Scripts\python.exe -m uvicorn sentinel.main:create_app --factory --host 127.0.0.1 --port 8000 --reload --reload-dir sentinel
```

```powershell
# Terminal 2: background jobs (requires PostgreSQL for leader lock; optional for UI work).
cd SENTINEL-Personal\backend
$env:SENTINEL_CONFIG_FILE = "sentinel.dev.env"
.\.venv\Scripts\python.exe -m sentinel.worker
```

```powershell
# Terminal 3: UI on :5173, proxies /api to :8000
cd SENTINEL-Personal\frontend
npm run dev
```

Open http://localhost:5173, sign in as `dev`, then pick **DEMO** in the header to see sample data
on every page.

A second copy next to one that is already running (other ports):

```powershell
# API on :8010
$env:SENTINEL_CONFIG_FILE = "sentinel.dev.env"
.\.venv\Scripts\python.exe -m uvicorn sentinel.main:create_app --factory --host 127.0.0.1 --port 8010 --reload --reload-dir sentinel
# UI on :5180 pointing at that API (Vite refuses a second dev server without --bypass-lock)
$env:VITE_API_URL = "http://127.0.0.1:8010"
npx vite --port 5180 --strictPort --bypass-lock
```

### One command instead of three terminals

`sentinel-launch` starts VictoriaMetrics, the gateway, the API and the worker together. It does
**not** start the UI, and its API listens on **8443**. Either run the UI with
`$env:VITE_API_URL = "http://127.0.0.1:8443"`, or start only the API and give it the port:

```powershell
cd SENTINEL-Personal\backend
.\.venv\Scripts\sentinel-launch.exe --env sentinel.dev.env all                 # everything it can find
.\.venv\Scripts\sentinel-launch.exe --env sentinel.dev.env --only api,worker all
.\.venv\Scripts\sentinel-launch.exe --env sentinel.dev.env api --host 127.0.0.1 --port 8000
.\.venv\Scripts\sentinel-launch.exe --env sentinel.dev.env worker
```

Parts it cannot start (for example no VictoriaMetrics binary on a laptop) are printed as
`skipped ...` and the rest still start. Ctrl+C stops every part it started.

---

## 2. Stop

Dev: press Ctrl+C in each terminal. If a terminal is gone, stop whatever still holds the port:

```powershell
Get-NetTCPConnection -LocalPort 8000,5173 -State Listen -ErrorAction SilentlyContinue |
  Select-Object -ExpandProperty OwningProcess -Unique |
  ForEach-Object { Stop-Process -Id $_ -Force }
```

If the API started with `--reload` hangs on "Waiting for connections to close", a request is
stuck. Press Ctrl+C a second time to force it; the log line before the hang names the request.

---

## 3. Windows VM: the four services

Installed by `pre-req\01-windows-services\install.ps1` (see `pre-req\README.md`). Run as Administrator:

```powershell
.\pre-req\01-windows-services\sentinel.ps1 status    # each service, its start type, and the API health check
.\pre-req\01-windows-services\sentinel.ps1 start     # stores first, then gateway, API, worker
.\pre-req\01-windows-services\sentinel.ps1 stop      # reverse order
.\pre-req\01-windows-services\sentinel.ps1 restart
.\pre-req\01-windows-services\sentinel.ps1 logs      # last 40 lines of each service's error log
```

Shortcuts in `pre-req\`: `install_service.ps1`, `status_service.ps1`, `uninstall_service.ps1`.
Service logs are in `C:\sentinel\logs` (`SENTINEL_LOG_DIR`, `backend/sentinel/config.py`).

---

## 4. Check the setup before and after go-live

```powershell
cd SENTINEL-Personal\backend
$env:SENTINEL_CONFIG_FILE = "C:\sentinel\config\sentinel.env"   # or sentinel.dev.env

.\.venv\Scripts\sentinel.exe setup-check            # every value still marked FILL / example / changeme, with file and line
.\.venv\Scripts\sentinel.exe setup-check --fetch    # also try to read each secret from CyberArk
.\.venv\Scripts\sentinel.exe readiness              # each data source: flowing, or why not
.\.venv\Scripts\sentinel.exe doctor                 # stores, directory and secrets reachable
.\.venv\Scripts\sentinel.exe doctor --json
.\.venv\Scripts\sentinel.exe smoke --url https://<sentinel-host>   # HTTP smoke test of a running API
.\.venv\Scripts\sentinel.exe ports                  # firewall ports table
.\.venv\Scripts\sentinel.exe inventory check        # validate the inventory YAML
.\.venv\Scripts\python.exe -m alembic upgrade head  # database migrations (reads SENTINEL_CONFIG_FILE, default C:\sentinel\config\sentinel.env)
```

`docs\rollout\production-readiness-map.md` lists each value `setup-check` asks for, by file and line.

---

## 5. DEMO data

DEMO needs nothing seeded: its metrics, logs and traces are generated inside the API process
(`backend/sentinel/demo/`, see `demo\README.md`). To also put sample problems, incidents and
changes into the database:

```powershell
cd SENTINEL-Personal\backend
.\.venv\Scripts\sentinel.exe demo seed --env-file sentinel.dev.env --reset      # --reset clears earlier demo rows first
.\.venv\Scripts\sentinel.exe demo purge --env-file sentinel.dev.env             # remove demo rows
.\.venv\Scripts\sentinel.exe demo purge --env-file sentinel.dev.env --metrics   # and demo series in VictoriaMetrics
```

DEMO is refused when `SENTINEL_ENVIRONMENT=prod` (`SENTINEL_DEMO_ENV` must be false there).

---

## 6. Debugging

**Slow or failing page.** Every `/api/*` answer carries two headers:

- `X-Request-ID`: find the same id in the API log to see that request's lines.
- `Server-Timing`: `total`, plus `vm` (VictoriaMetrics) and `ch` (ClickHouse) time and call count.
  The API also logs `Slow request GET /api/...: 1558.9ms (vm=..., ch=...)` for slow calls.

```powershell
curl.exe -i http://127.0.0.1:8000/api/ping
```

In the browser: F12, Network tab, click the request; Headers shows both values.

**Try one query by hand.** The Metrics page (`/metrics`) runs PromQL against the selected
environment. From PowerShell, after signing in through the UI, copy the `sentinel_session`
cookie (F12, Application, Cookies):

```powershell
curl.exe -s -b "sentinel_session=<cookie>" -H "X-Sentinel-Env: stg_demo" "http://127.0.0.1:8000/api/metrics/query?q=up"
```

`X-Sentinel-Env` picks the environment: `prod`, `staging` or `stg_demo` (DEMO).

**Step through Python.** Put `breakpoint()` on the line you want, then run the API in a
terminal without `--reload` (not as a service):

```powershell
.\.venv\Scripts\python.exe -m uvicorn sentinel.main:create_app --factory --host 127.0.0.1 --port 8000
```

**A request hangs.** Get every thread's stack. For a test:

```powershell
.\.venv\Scripts\python.exe -X faulthandler -m pytest tests\api\test_infra.py -q -o faulthandler_timeout=60
```

---

## 7. Tests

```powershell
# Backend
cd SENTINEL-Personal\backend
.\.venv\Scripts\python.exe -m pytest -q                    # all
.\.venv\Scripts\python.exe -m pytest tests\demo -q         # one folder
.\.venv\Scripts\python.exe -m pytest -q -k infra           # by name

# Frontend
cd SENTINEL-Personal\frontend
npx tsc -b; npx vitest run; npx eslint .
```

## Demo Cleanup Script (`scripts/remove-demo.py`)

Run from `SENTINEL-Personal/` after STG/PROD validation is complete:

```powershell
# Dry-run preview (default, makes no changes)
backend\.venv\Scripts\python.exe scripts\remove-demo.py

# Disable SENTINEL_DEMO_ENV, hide the UI DEMO button, back up & delete fixtures/*demo*
backend\.venv\Scripts\python.exe scripts\remove-demo.py --apply

# List all remaining demo references in backend/frontend/tests
backend\.venv\Scripts\python.exe scripts\remove-demo.py --check

# Optional: remove backend/sentinel/demo/ only after --check shows 0 imports
backend\.venv\Scripts\python.exe scripts\remove-demo.py --apply --delete-demo-package
```

## Export Firewall Request List (`sentinel paths --export`)

Export all auto-derived connectivity paths from `inventory/` to a CSV file for the network/firewall team:

```powershell
Set-Location SENTINEL-Personal\backend
$env:SENTINEL_INVENTORY_DIR="..\inventory"
.\.venv\Scripts\python.exe -m sentinel.cli paths --export ..\infra\deploy\firewall-paths.csv
```
