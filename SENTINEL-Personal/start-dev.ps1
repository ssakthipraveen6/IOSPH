<#
.SYNOPSIS
    Starts SENTINEL-Personal Backend API (:8000) and Frontend Vite Dev Server (:5173) locally.
.USAGE
    .\start-dev.ps1
    .\start-dev.ps1 -NoBrowser
#>
param(
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot

# 1. Ensure frontend dependencies exist
if (-not (Test-Path (Join-Path $Root "frontend\node_modules"))) {
    Write-Host "Installing frontend dependencies..."
    Push-Location (Join-Path $Root "frontend")
    npm ci
    Pop-Location
}

# 2. Launch Backend API in a new PowerShell window
$apiCmd = @"
Set-Location '$Root\backend'
`$env:SENTINEL_ENVIRONMENT='staging'
`$env:SENTINEL_ENVIRONMENTS='["prod","staging"]'
`$env:SENTINEL_DIRECTORY='fake'
`$env:SENTINEL_SECRET_PROVIDER='env'
`$env:SENTINEL_INVENTORY_DIR='../inventory'
`$env:SENTINEL_DEMO_ENV='true'
`$env:SENTINEL_DEMO_INVENTORY_DIR='../fixtures/inventory-demo'
`$env:SENTINEL_EXCEL_DASHBOARDS_DIR='../inventory/excel-dashboards'
`$env:SENTINEL_UI_MAX_PHASE='3'
`$env:SENTINEL_API_METRICS_PUSH='false'
`$env:SENTINEL_DATABASE_URL='sqlite:///./sentinel_dev.db'
.\.venv\Scripts\python.exe -m uvicorn sentinel.main:create_app --factory --host 127.0.0.1 --port 8000
"@
Start-Process powershell -ArgumentList "-NoExit", "-Command", $apiCmd

# 3. Launch Frontend Vite server in a new PowerShell window
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$Root\frontend'; npm run dev -- --port 5173"

# 4. Open browser unless -NoBrowser is passed
if (-not $NoBrowser) {
    Start-Sleep -Seconds 3
    Start-Process "http://localhost:5173"
}

Write-Host "SENTINEL-Personal launched: Backend http://127.0.0.1:8000 | Frontend http://localhost:5173"
