<#
.SYNOPSIS
  One command to start, stop, restart or check all four SENTINEL Windows services.

.DESCRIPTION
  install.ps1 registers the services (victoriametrics, otelcol-gateway, sentinel-api,
  sentinel-worker) to start automatically at boot and restart after a failure. Use this
  script, as Administrator, to control them together in the right order:

    .\pre-req\01-windows-services\sentinel.ps1 start      # stores first, then the gateway, API and worker
    .\pre-req\01-windows-services\sentinel.ps1 stop       # the reverse order
    .\pre-req\01-windows-services\sentinel.ps1 restart
    .\pre-req\01-windows-services\sentinel.ps1 status     # state of each service and the API health check
    .\pre-req\01-windows-services\sentinel.ps1 logs       # last 40 lines of each service's error log
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("start", "stop", "restart", "status", "logs")]
    [string]$Action,
    [string]$Root = "C:\sentinel",
    [string]$HealthUrl = "https://localhost:8443/api/health"
)

$ErrorActionPreference = "Stop"
$Services = @("victoriametrics", "otelcol-gateway", "sentinel-api", "sentinel-worker")
$LogDir = Join-Path $Root "logs"

function Assert-Admin {
    $p = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Run this as Administrator." }
}

function Assert-Installed {
    $missing = $Services | Where-Object { -not (Get-Service -Name $_ -ErrorAction SilentlyContinue) }
    if ($missing) { throw "Not installed: $($missing -join ', '). Run pre-req\01-windows-services\install.ps1 first." }
}

function Start-All {
    foreach ($svc in $Services) {
        if ((Get-Service -Name $svc).Status -ne "Running") {
            Start-Service -Name $svc
            Start-Sleep -Seconds 3
        }
        $s = (Get-Service -Name $svc).Status
        if ($s -ne "Running") { throw "$svc did not start ($s); see $LogDir\$svc.err.log" }
        Write-Host "  $svc running"
    }
}

function Stop-All {
    [array]::Reverse($Services)
    foreach ($svc in $Services) {
        Stop-Service -Name $svc -ErrorAction SilentlyContinue
        Write-Host "  $svc $((Get-Service -Name $svc).Status.ToString().ToLower())"
    }
    [array]::Reverse($Services)
}

function Show-Status {
    foreach ($svc in $Services) {
        $s = Get-Service -Name $svc -ErrorAction SilentlyContinue
        $state = if ($s) { $s.Status } else { "not installed" }
        $start = if ($s) { $s.StartType } else { "" }
        Write-Host ("  {0,-18} {1,-10} {2}" -f $svc, $state, $start)
    }
    try {
        # Certificates are often internal: the check only asks whether the API answers.
        $req = @{ Uri = $HealthUrl; UseBasicParsing = $true; TimeoutSec = 10; ErrorAction = "Stop" }
        if ($PSVersionTable.PSVersion.Major -ge 7) { $req.SkipCertificateCheck = $true }  # Windows PowerShell 5.1 has no such switch
        $r = Invoke-WebRequest @req
        Write-Host "  API health: HTTP $($r.StatusCode)"
    } catch {
        Write-Host "  API health: no answer from $HealthUrl ($($_.Exception.Message))" -ForegroundColor Yellow
    }
}

switch ($Action) {
    "start"   { Assert-Admin; Assert-Installed; Start-All; Show-Status }
    "stop"    { Assert-Admin; Assert-Installed; Stop-All }
    "restart" { Assert-Admin; Assert-Installed; Stop-All; Start-All; Show-Status }
    "status"  { Show-Status }
    "logs"    {
        foreach ($svc in $Services) {
            $f = Join-Path $LogDir "$svc.err.log"
            Write-Host "==> $f" -ForegroundColor Cyan
            if (Test-Path $f) { Get-Content $f -Tail 40 } else { Write-Host "  (no log yet)" }
        }
    }
}
