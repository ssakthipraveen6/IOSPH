<#
.SYNOPSIS
  Removes the SENTINEL services and program files. Config, data and logs are kept
  unless -RemoveData is given.
#>
param(
    [string]$Root = "C:\sentinel",
    [switch]$RemoveData
)

$ErrorActionPreference = "Stop"
foreach ($svc in @("sentinel-worker", "sentinel-api", "otelcol-gateway", "victoriametrics")) {
    $wrapper = Join-Path $Root "services\$svc.exe"
    if (Get-Service -Name $svc -ErrorAction SilentlyContinue) {
        Stop-Service -Name $svc -Force -ErrorAction SilentlyContinue
        if (Test-Path $wrapper) { & $wrapper uninstall | Out-Null } else { sc.exe delete $svc | Out-Null }
    }
}
Get-ScheduledTask -TaskName "SENTINEL backup *" -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$false
foreach ($part in @("current", "previous", "failed_upgrade", "services", "bin")) {
    $p = Join-Path $Root $part
    if (Test-Path $p) { Remove-Item -Recurse -Force $p }
}
if ($RemoveData) {
    foreach ($part in @("data", "logs", "config")) {
        $p = Join-Path $Root $part
        if (Test-Path $p) { Remove-Item -Recurse -Force $p }
    }
    Write-Host "SENTINEL removed, including config, data and logs."
} else {
    Write-Host "SENTINEL removed. Kept: $Root\config, $Root\data, $Root\logs, $Root\inventory."
}
