<#
.SYNOPSIS
  Upgrade SENTINEL from a new offline bundle, or roll back to the previous release.
  Upgrade: run from the NEW bundle:  .\pre-req\01-windows-services\upgrade.ps1
  Rollback:                          .\pre-req\01-windows-services\upgrade.ps1 -Rollback
#>
param(
    [string]$Root = "C:\sentinel",
    [string]$PythonExe = "C:\Program Files\Python312\python.exe",
    [switch]$SkipMigrations,
    [switch]$Rollback
)

$ErrorActionPreference = "Stop"
$Current = Join-Path $Root "current"
$Previous = Join-Path $Root "previous"
$StopOrder = @("sentinel-worker", "sentinel-api", "otelcol-gateway", "victoriametrics")
$StartOrder = @("victoriametrics", "otelcol-gateway", "sentinel-api", "sentinel-worker")

if ($Rollback) {
    if (-not (Test-Path $Previous)) { throw "No previous release found at $Previous" }
    foreach ($svc in $StopOrder) { Stop-Service -Name $svc -Force -ErrorAction SilentlyContinue }
    $Failed = Join-Path $Root "failed_upgrade"
    if (Test-Path $Failed) { Remove-Item -Recurse -Force $Failed }
    Move-Item $Current $Failed
    Move-Item $Previous $Current
    foreach ($svc in $StartOrder) { Start-Service -Name $svc }
    Write-Host "Rolled back to the previous release. Database migrations are not reversed;"
    Write-Host "if the new release added one, run: alembic downgrade <revision> from $Current\backend."
    exit 0
}

# install.ps1 keeps the running release as 'previous', installs the new one and restarts.
& (Join-Path $PSScriptRoot "install.ps1") -Root $Root -PythonExe $PythonExe -SkipMigrations:$SkipMigrations
Write-Host "Upgrade complete. Check the Platform health page, or run: sentinel smoke."
