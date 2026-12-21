# SENTINEL Master Quick Reference

One-liner index of which file to open for each action.

## Build, Run & Install
- **Start / stop SENTINEL (local dev, API + worker + UI)** → `AGENT_CONTEXT.md` (§5) or `sentinel-launch --env sentinel.env all --port 8000` (`README.md`)
- **Start / stop / restart SENTINEL (STG / PROD Windows services)** → `infra/pre-req/01-windows-services/sentinel.ps1` & `docs/rollout/RUNBOOK.md` (§1)
- **Agent / coding context & conventions** → `AGENT_CONTEXT.md`
- **Build offline intranet bundle** → `infra/deploy/build-bundle.ps1` (versions/checksums: `infra/deploy/versions.json`)
- **Download ClickHouse RPMs + offline zip on jumpserver** → `infra/deploy/download-offline-artifacts.ps1`
- **Install / upgrade Windows services** → `infra/pre-req/01-windows-services/install.ps1` & `upgrade.ps1`
- **Install ClickHouse on RHEL 9** → `infra/pre-req/03-clickhouse-rhel/README.md` & `install-rhel.sh`
- **Roll out host agents & probe** → `infra/pre-req/02-agent-and-probe/README.md`
- **Certs / IIS / 502 fallback** → `infra/pre-req/05-certs-and-iis/README.md` & `frontend/public/unavailable.html`
- **ChatOps (Slack / Teams buttons)** → `infra/pre-req/06-chatops/README.md`

## Configure (STG / PROD)
- **Replace every `FILL-...` line by line** → `docs/rollout/production-readiness-map.md`
- **Environment settings template** → `config/sentinel.env.example` (active: `config/sentinel.env`)
- **CyberArk secret object names (no passwords)** → `config/secrets.yaml`
- **Log redaction regexes** → `config/redaction.yaml`
- **Firewall ports list** → `infra/deploy/PORTS.md` (or run `sentinel ports`; export paths: `sentinel paths --export <file.csv>`)
- **App inventory, hosts `.ini`, `freshness_seconds`, credentials** → `docs/guides/inventory.md` & `inventory/apps/_TEMPLATE.yaml`
- **Excel / CSV dashboards & `donut` charts** → `docs/guides/excel-dashboards.md` & `config/excel-charts.yaml`
- **Excel / CSV visible column filter** → `config/excel-visible-columns.txt`
- **Remove demo data & UI `DEMO` button** → `scripts/remove-demo.py` (usage in `docs/rollout/RUNBOOK.md`)

## Operate & Troubleshoot
- **Daily ops, migrations (`0031_alert_noise`), retention, S3 check** → `docs/rollout/RUNBOOK.md`
- **CLI debug & diagnostics (`doctor`, `smoke`, `setup-check`, `paths`)** → `docs/rollout/cli-debug-guide.md`
- **STG → PROD go-live sign-off checklist** → `docs/rollout/go-live-checklist.md`
- **Fastest path to bring up STG/PROD** → `docs/rollout/easy-win-prod-stg-guide.md`

## Understand Code & Views
- **Architecture overview & data flow** → `docs/architecture/architecture.md`
- **Every UI view → frontend component → backend API** → `docs/architecture/views-and-files-map.md`
- **Deep per-file / per-function guide (auto-generated)** → `docs/architecture/Details.md`
- **Leadership & shared-infra metric mapping** → `docs/architecture/leadership-view-mapping.md`

## Track Progress & Validation
- **Latest sprint progress & test counts (R14 + Tracks 1–4)** → `docs/validation/remaining-plan-progress.md`
- **Open items still needing STG/PROD/vendor input** → `docs/architecture/implementation-plan-final-remaining.md`
- **20 Dec changelog** → `docs/changes-2026-12-20.md`
## All documentation index
- **All documentation index** → `docs/README.md`

## Quick Start / Stop Commands (Windows PowerShell)

**STG / PROD (Administrator, all 4 services in order):**
```powershell
.\pre-req\01-windows-services\sentinel.ps1 start
.\pre-req\01-windows-services\sentinel.ps1 stop
.\pre-req\01-windows-services\sentinel.ps1 restart
.\pre-req\01-windows-services\sentinel.ps1 status
.\pre-req\01-windows-services\sentinel.ps1 logs
```

**Local dev (API + worker together):**
```powershell
cd backend
.\.venv\Scripts\sentinel-launch.exe --env sentinel.env all --port 8000
```

**Local dev (React UI with live reload on `http://localhost:5173`):**
```powershell
cd frontend
npm run dev -- --port 5173
```
