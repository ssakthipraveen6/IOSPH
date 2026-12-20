# SENTINEL-Personal — Agent Context

Load this file at the start of a session to understand the repository structure, configuration model, conventions, and verification commands for **SENTINEL-Personal**.

---

## 1. Architecture & Tech Stack
- **Backend (`backend/sentinel/`):** Python 3.12+, FastAPI, SQLAlchemy + Alembic (SQLite for local/dev, PostgreSQL 16 in prod/CI), VictoriaMetrics (metrics), ClickHouse (logs/traces), APScheduler (background jobs), `httpx` (via `sentinel.net.make_client` with verified TLS), `openpyxl` (Excel dashboards).
- **Frontend (`frontend/src/`):** React + TypeScript + Vite, React Router, `@tanstack/react-query` (`staleTime: 60_000`, `refetchOnWindowFocus: false`, `sessionStorage` persistence cleared on sign-out, throttled idle chunk & route prefetching in `src/shell/prefetch.ts`).
- **Probe (`probe/`):** Stdlib-only host probe (`sentinel_probe`) with tests in `probe/tests/`.

---

## 2. Repository Layout (`SENTINEL-Personal/`)
| Path | Purpose |
| :--- | :--- |
| `backend/` | FastAPI app (`sentinel/main.py`), API routers (`sentinel/api/`), auth, secrets, collectors, correlation, alerts, and `pytest` suite (`backend/tests/`). |
| `frontend/` | React UI (`src/views/`, `src/shell/`, `src/shared/`, `src/auth/`), Vitest unit tests, and Playwright E2E (`frontend/e2e/`). |
| `config/` | Runtime config (`sentinel.env`, `sentinel.env.example`), CyberArk mapping (`secrets.yaml`), local staging secrets (`secrets.local.env`, gitignored in root `.gitignore`), log redaction (`redaction.yaml`), probe config (`probe.json`), Excel column filter (`excel-visible-columns.txt`), Excel/CSV chart definitions (`excel-charts.yaml`). |
| `scripts/` | Maintenance helpers (`scripts/remove-demo.py` to disable/hide/back up demo data once STG/PROD is live). |
| `inventory/` | Active turnkey estate (`shared.yaml`, `apps/*.yaml`, `hosts/*.ini`, `excel-dashboards/`, `versions/eol.yaml`, `technologies.yaml`, `action-templates.yaml`, `correlation.yaml`, `anomaly.yaml`). |
| `infra/` | Packaging & server setup (`infra/deploy/build-bundle.ps1`, `PORTS.md`, `versions.json`, `infra/pre-req/` Windows/Ansible/ClickHouse/IIS/ChatOps). |
| `fixtures/` | Non-prod samples & test fixtures (`inventory-example/`, `inventory-demo/`, `excel-dashboards-example/`, `excel-dashboards-demo/`, `demo/`). |
| `docs/` | Grouped docs (`docs/rollout/`, `docs/guides/`, `docs/architecture/`, `docs/validation/`, `docs/archive/` including `theme-backup/`). |

---

## 3. Configuration, Secrets & Environments
- **Environment Toggle (`PROD` / `STG` / `DEMO`):**
  - Controlled by `SENTINEL_ENVIRONMENT`, `SENTINEL_ENVIRONMENTS`, and `SENTINEL_DEMO_ENV=true` (`stg_demo` synthetic workspace).
  - Requests carry `X-Sentinel-Env` header; query keys in React Query include `env`.
- **Secrets:**
  - **Production (`SENTINEL_SECRET_PROVIDER=ccp`):** CyberArk CCP (`config/sentinel.env` + `config/secrets.yaml`). `SecretCache` (`backend/sentinel/secrets/__init__.py`) caches fetched secrets in memory for **600s (10 min)**.
  - **Local / Staging (`SENTINEL_SECRET_PROVIDER=env`):** `EnvProvider` (`backend/sentinel/secrets/env.py`) reads `SENTINEL_SECRET_*` from process env or `config/secrets.local.env` (skipping `FILL-*` placeholders; strictly blocked when `environment == "prod"`).
- **Excel Dashboards (`/excel-dashboards`):**
  - Default **All Apps Stats** summary (`GET /api/excel-dashboards/stats`) + admin-only `.xlsx` upload (`POST /api/excel-dashboards/upload` via raw binary body + `?filename=`).
  - Visible/allowed columns are filtered by `config/excel-visible-columns.txt` (`[default]` or `[<app_id>]`).

---

## 4. Auth, Roles & UI Conventions
- **Roles (`backend/sentinel/auth/`):** `viewer`, `operator`, `manager`, `admin`.
  - Default member lists in `config/sentinel.env` / `config.py`: `SENTINEL_ADMIN_USERS=["dev","admin"]`, `SENTINEL_VIEWER_USERS=["user"]`.
  - `StagingFakeDirectory` (`SENTINEL_DIRECTORY=fake`, staging only) authenticates configured admins/viewers with `display_name=username`.
  - Header (`src/shell/Header.tsx`) greets `Welcome, {user.username}`.
- **Admin-Only Views:** `features`, `settings`, `inventory`, `collectors`, `alert-rules` have `minRole: "admin"` in `src/shell/nav.ts` and are guarded in `src/App.tsx`.
- **Features & Switches (`/features`):**
  - Supports toggling/pausing individual views, collectors, jobs, correlation rules, apps, components, node groups, checks, log rules, signals, and log patterns.
  - Disabling/pausing requires a **mandatory reason**; tracks `by` & `at`; highlights all disabled views in a top banner.
- **Navigation & Favorites:**
  - Per-user Favorites (`src/shell/favorites.ts`, `src/views/favorites/FavoritesView.tsx`, sidebar `☆`/`★` + top `FAVORITES` section) stored in `localStorage` under `sentinel.favorites.<username>`.
  - `Maintenance windows` is a tab inside `/changes?tab=maintenance` (`/maintenance` redirects).
  - `Per-app posture` (compliance) is a tab inside `/security?tab=posture` (`/compliance` redirects).

---

## 5. Verification & Dev Commands (Windows PowerShell)

### Start Local Dev Servers
- **Backend API (`127.0.0.1:8000`):**
  ```powershell
  Set-Location "backend"
  $env:SENTINEL_ENVIRONMENT="staging"; $env:SENTINEL_ENVIRONMENTS='["prod","staging"]'
  $env:SENTINEL_DIRECTORY="fake"; $env:SENTINEL_SECRET_PROVIDER="env"
  $env:SENTINEL_INVENTORY_DIR="../inventory"; $env:SENTINEL_DEMO_ENV="true"
  $env:SENTINEL_DEMO_INVENTORY_DIR="../fixtures/inventory-demo"
  $env:SENTINEL_EXCEL_DASHBOARDS_DIR="../inventory/excel-dashboards"; $env:SENTINEL_UI_MAX_PHASE="3"
  $env:SENTINEL_API_METRICS_PUSH="false"; $env:SENTINEL_DATABASE_URL="sqlite:///./sentinel_dev.db"
  .\.venv\Scripts\python.exe -m uvicorn sentinel.main:create_app --factory --host 127.0.0.1 --port 8000
  ```
- **Frontend (`http://localhost:5173`):**
  ```powershell
  Set-Location "frontend"
  npm run dev -- --port 5173
  ```

### Test & Build Suites
- **Backend `pytest` (cache kept in `backend/.venv/.pytest_cache`):**
  ```powershell
  Set-Location "backend"
  .\.venv\Scripts\python.exe -m pytest -q
  ```
- **Probe `pytest`:**
  ```powershell
  backend\.venv\Scripts\python.exe -m pytest -q probe/tests
  ```
- **Frontend checks:**
  ```powershell
  Set-Location "frontend"
  npx tsc -b; npx vitest run; npm run lint; npm run build
  ```
- **Playwright E2E (isolated ports & DB):**
  ```powershell
  Set-Location "frontend"
  $env:PW_API_PORT="8011"; $env:PW_UI_PORT="5179"
  npx playwright test --project=default --workers=1
  ```

---

## 6. Guardrails & Gotchas
1. **TLS Enforcement:** Never instantiate bare `httpx.Client(` in `backend/sentinel/` — always use `sentinel.net.make_client(...)` (`tests/test_no_insecure_tls.py` enforces this).
2. **Multipart Form Uploads:** `python-multipart` is not in `pyproject.toml`; use raw `await request.body()` + query parameters for binary uploads (see `POST /api/excel-dashboards/upload`).
3. **Hygiene:** Never commit `config/secrets.local.env`, `*.db`, or `dist-bundle/`. Preserve `docs/archive/theme-backup/`.
4. **Readiness Contract:** Any new menu view ID added to `frontend/src/shell/nav.ts` must either map to a source in `frontend/src/shared/readiness.ts` or be listed in `no_data_views` in `backend/tests/readiness/test_readiness.py`.
5. **Network flows:** any new outbound connection (new setting URL, new component kind the worker or gateway reaches) gets a `Flow` in `backend/sentinel/flows.py`; then regenerate `infra/deploy/PORTS.md` from `fixtures/inventory-example` (`backend/tests/test_flows.py` compares them). Switched-off apps and components (`enabled: false`) never get flows, secrets or receivers (`flows.py`, `collect/gateway_env.py`, `setup_check.py`).
6. **Agent host paths:** values rendered into `probe.json` / agent configs must be paths on the agent host (`agent_*` settings), never the SENTINEL VM's own paths such as `SENTINEL_CA_BUNDLE`.

---

## 7. Adding New Functions, APIs, or Views

### Backend (`backend/sentinel/`)
1. **Domain Logic:** Add module/functions under the appropriate package (`alerts/`, `collect/`, `correlate/`, `actions/`, `predict/`, etc.).
2. **API Router:** Add/update `backend/sentinel/api/<feature>.py` and register in `backend/sentinel/main.py`:
   - Enforce RBAC with `Depends(require_role(Role.viewer | Role.operator | Role.admin))`.
   - Scope data by environment (`PROD`/`STG`/`DEMO`) with `request_scope(request)` / `request_scopes(request)` (`sentinel/envscope.py`).
   - Add `@cached_view(seconds)` (`sentinel/api/cache.py`) on read-heavy GET endpoints.
   - Use `sentinel.net.make_client(...)` for outbound HTTP and `get_secret("<name>")` + `config/secrets.yaml` for credentials.
3. **Database / Config:** Add SQLAlchemy models + Alembic migration in `backend/migrations/versions/` if adding tables/columns; add new settings to `backend/sentinel/config.py`, `config/sentinel.env`, `config/sentinel.env.example`, and `docs/rollout/production-readiness-map.md`.
4. **Tests:** Add `backend/tests/...` (using `fixtures/inventory-example` / `fixtures/inventory-demo`).

### Frontend (`frontend/src/`)
1. **View Component:** Create `frontend/src/views/<feature>/<Feature>View.tsx` using `<ViewFrame>`, `useApi` / `apiFetch`, and shared primitives (`DataTable`, `BarChart`, `Donut`, `TimeSeries`, `KpiStrip`, `EmptyState`).
2. **Wiring:**
   - Lazy-load and route in `frontend/src/App.tsx`.
   - Add to `NAV` (with `phase` and optional `minRole: "admin"`) in `frontend/src/shell/nav.ts`, icon in `NavIcons.tsx`, and chunk/paths in `prefetch.ts`.
   - Register the view ID in `ALL_VIEW_IDS` (`backend/sentinel/api/switches.py`), `backend/sentinel/api/view_gate.py`, and `frontend/src/shared/readiness.ts` (or `no_data_views` in `backend/tests/readiness/test_readiness.py`).
3. **Tests & Docs:** Add `<Feature>View.test.tsx`, run the Section 5 test/build suites, and update `docs/architecture/Details.md` and `docs/architecture/views-and-files-map.md`.

<!-- claude-docs-sync-1220 -->
## Current plan (20 Dec 2026)

Build from [docs/architecture/implementation-plan-final-remaining.md](docs/architecture/implementation-plan-final-remaining.md) (wins over implementation-plan-final.md). Rules: no git commands, no new dependencies, `FILL-` placeholders instead of fake values, stale/unreachable/unknown count as down, every role may use SSO, LDAP or password.
