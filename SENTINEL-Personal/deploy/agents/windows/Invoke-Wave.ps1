<#
.SYNOPSIS
  Roll the SENTINEL agent out to one wave of Windows hosts, one host at a time.
.DESCRIPTION
  For each host: copy the bundle and the host's rendered configs over WinRM,
  install, then wait until SENTINEL reports the host as "reporting". If a host
  does not report within -WaitMinutes it is rolled back and the wave stops.
  Get the host list from: sentinel agents waves --app <app> --size 10%
  Render configs with:   sentinel agents render --os windows --out <RenderedRoot> --hosts ...
.EXAMPLE
  .\Invoke-Wave.ps1 -Hosts jnk-win-01,jnk-win-02 -BundleDir D:\bundle\agent-windows -RenderedRoot D:\rendered `
    -SentinelUrl https://sentinel.example.internal -CcpUrl https://ccp.example.internal -CcpAppId SENTINEL `
    -CcpSafe SF-SENTINEL -CcpObject SENTINEL-INGEST-TOKEN -CcpCertThumbprint 0123ABCD...
#>
param(
  [Parameter(Mandatory = $true)][string[]]$Hosts,
  [Parameter(Mandatory = $true)][string]$BundleDir,
  [Parameter(Mandatory = $true)][string]$RenderedRoot,
  [Parameter(Mandatory = $true)][string]$SentinelUrl,
  [Parameter(Mandatory = $true)][string]$CcpUrl,
  [Parameter(Mandatory = $true)][string]$CcpAppId,
  [Parameter(Mandatory = $true)][string]$CcpSafe,
  [string]$CcpObject = "SENTINEL-INGEST-TOKEN",
  [Parameter(Mandatory = $true)][string]$CcpCertThumbprint,
  [int]$WaitMinutes = 5,
  [switch]$Rollback
)

$ErrorActionPreference = "Stop"
$Install = Join-Path $PSScriptRoot "Install-SentinelAgent.ps1"
$RemoteStage = "C:\ProgramData\SENTINEL\stage"

function Get-IngestToken {
  $cert = Get-Item ("Cert:\CurrentUser\My\" + $CcpCertThumbprint)
  $q = "AppID=$([uri]::EscapeDataString($CcpAppId))&Safe=$([uri]::EscapeDataString($CcpSafe))&Object=$([uri]::EscapeDataString($CcpObject))"
  $resp = Invoke-RestMethod -Method Get -Uri "$CcpUrl/AIMWebService/api/Accounts?$q" -Certificate $cert
  if (-not $resp.Content) { throw "CyberArk returned no token" }
  return $resp.Content
}

function Get-HostState([string]$HostName, [string]$Token) {
  try {
    $r = Invoke-RestMethod -Method Get -Uri "$SentinelUrl/api/ingest/fleet-state/$HostName" -Headers @{ Authorization = "Bearer $Token" }
    return $r.state
  } catch {
    return "unknown"
  }
}

$token = if ($Rollback) { $null } else { Get-IngestToken }

foreach ($h in $Hosts) {
  Write-Host "== $h"
  $session = New-PSSession -ComputerName $h
  try {
    if ($Rollback) {
      Invoke-Command -Session $session -FilePath $Install -ArgumentList "-", "-", "C:\ProgramData\SENTINEL\agent", $true
      continue
    }
    Invoke-Command -Session $session -ScriptBlock {
      param($stage)
      if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
      New-Item -ItemType Directory -Force -Path "$stage\bundle", "$stage\rendered" | Out-Null
    } -ArgumentList $RemoteStage
    Copy-Item -ToSession $session -Path (Join-Path $BundleDir "*") -Destination "$RemoteStage\bundle" -Recurse -Force
    Copy-Item -ToSession $session -Path (Join-Path (Join-Path $RenderedRoot $h) "*") -Destination "$RemoteStage\rendered" -Recurse -Force
    Invoke-Command -Session $session -FilePath $Install -ArgumentList "$RemoteStage\bundle", "$RemoteStage\rendered", "C:\ProgramData\SENTINEL\agent", $false

    $deadline = (Get-Date).AddMinutes($WaitMinutes)
    $state = "unknown"
    while ((Get-Date) -lt $deadline) {
      $state = Get-HostState $h $token
      if ($state -eq "reporting") { break }
      Start-Sleep -Seconds 10
    }
    if ($state -ne "reporting") {
      Write-Warning "$h is '$state' after $WaitMinutes minutes: rolling it back and stopping the wave."
      Invoke-Command -Session $session -FilePath $Install -ArgumentList "-", "-", "C:\ProgramData\SENTINEL\agent", $true
      throw "Wave stopped at $h"
    }
    Write-Host "$h is reporting."
  } finally {
    Remove-PSSession $session
  }
}
