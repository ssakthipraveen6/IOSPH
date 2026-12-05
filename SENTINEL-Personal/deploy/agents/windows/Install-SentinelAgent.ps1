<#
.SYNOPSIS
  Install, upgrade or roll back the SENTINEL agent on this Windows host.
.DESCRIPTION
  Runs on the target host (Invoke-Wave.ps1 copies the bundle and this host's
  rendered configs first, then calls this script). Layout:
    <InstallDir>\current   the running version (binaries, configs, WinSW wrappers)
    <InstallDir>\prev      the version before the last upgrade, used by -Rollback $true
  The collector is started through "sentinel-probe.exe launch-collector", which
  reads the ingest token from CyberArk with this host's client certificate and
  passes it to the collector in its environment only. Nothing secret is written.
#>
param(
  [Parameter(Mandatory = $true)][string]$BundleDir,
  [Parameter(Mandatory = $true)][string]$RenderedDir,
  [string]$InstallDir = "C:\ProgramData\SENTINEL\agent",
  # A plain bool (not a switch) so Invoke-Command -FilePath can pass it by position.
  [bool]$Rollback = $false
)

$ErrorActionPreference = "Stop"
$Current = Join-Path $InstallDir "current"
$Prev = Join-Path $InstallDir "prev"
$Services = @(
  @{ Id = "sentinel-otelcol"; Wrapper = "sentinel-otelcol-svc" },
  @{ Id = "sentinel-probe"; Wrapper = "sentinel-probe-svc" }
)

function Stop-SentinelServices {
  foreach ($s in $Services) {
    $svc = Get-Service -Name $s.Id -ErrorAction SilentlyContinue
    if ($svc -and $svc.Status -ne "Stopped") { Stop-Service -Name $s.Id -Force }
  }
}

function Start-SentinelServices {
  foreach ($s in $Services) {
    $wrapper = Join-Path $Current ($s.Wrapper + ".exe")
    if (-not (Get-Service -Name $s.Id -ErrorAction SilentlyContinue)) {
      & $wrapper install
      if ($LASTEXITCODE -ne 0) { throw "WinSW install failed for $($s.Id) (exit $LASTEXITCODE)" }
    }
    Start-Service -Name $s.Id
  }
}

function Write-WinSWConfig([string]$Wrapper, [string]$Id, [string]$Name, [string]$Arguments) {
  $xml = @"
<service>
  <id>$Id</id>
  <name>$Name</name>
  <description>$Name</description>
  <executable>$Current\sentinel-probe.exe</executable>
  <arguments>$Arguments</arguments>
  <workingdirectory>$Current</workingdirectory>
  <startmode>Automatic</startmode>
  <onfailure action="restart" delay="10 sec"/>
  <log mode="roll-by-size"><sizeThreshold>10240</sizeThreshold><keepFiles>5</keepFiles></log>
  <logpath>$InstallDir\logs</logpath>
</service>
"@
  [System.IO.File]::WriteAllText((Join-Path $Current ($Wrapper + ".xml")), $xml, (New-Object System.Text.UTF8Encoding($false)))
}

if ($Rollback) {
  if (-not (Test-Path (Join-Path $Prev "otelcol-contrib.exe"))) {
    Write-Warning "No previous version in $Prev; stopping the agent and leaving it stopped."
    Stop-SentinelServices
    return
  }
  Stop-SentinelServices
  Remove-Item -Recurse -Force $Current
  Copy-Item -Recurse -Force $Prev $Current
  Start-SentinelServices
  Write-Output "Rolled back to the previous version."
  return
}

foreach ($f in @("otelcol-contrib.exe", "sentinel-probe.exe", "WinSW-x64.exe")) {
  if (-not (Test-Path (Join-Path $BundleDir $f))) { throw "Bundle is missing $f in $BundleDir" }
}
foreach ($f in @("collector.yaml", "probe.json")) {
  if (-not (Test-Path (Join-Path $RenderedDir $f))) { throw "Rendered config is missing $f in $RenderedDir (run: sentinel agents render --os windows)" }
}

New-Item -ItemType Directory -Force -Path $InstallDir, (Join-Path $InstallDir "logs"), "C:\ProgramData\sentinel-otel" | Out-Null

# Keep the running version for rollback.
if (Test-Path (Join-Path $Current "otelcol-contrib.exe")) {
  if (Test-Path $Prev) { Remove-Item -Recurse -Force $Prev }
  Copy-Item -Recurse -Force $Current $Prev
}

Stop-SentinelServices
New-Item -ItemType Directory -Force -Path $Current | Out-Null
Copy-Item -Force (Join-Path $BundleDir "otelcol-contrib.exe") $Current
Copy-Item -Force (Join-Path $BundleDir "sentinel-probe.exe") $Current
Copy-Item -Force (Join-Path $RenderedDir "collector.yaml") $Current
Copy-Item -Force (Join-Path $RenderedDir "probe.json") $Current
foreach ($s in $Services) {
  Copy-Item -Force (Join-Path $BundleDir "WinSW-x64.exe") (Join-Path $Current ($s.Wrapper + ".exe"))
}

Write-WinSWConfig "sentinel-otelcol-svc" "sentinel-otelcol" "SENTINEL agent collector" `
  "launch-collector --config `"$Current\probe.json`" --otelcol `"$Current\otelcol-contrib.exe`" --collector-config `"$Current\collector.yaml`""
Write-WinSWConfig "sentinel-probe-svc" "sentinel-probe" "SENTINEL host probe" `
  "run --config `"$Current\probe.json`""

Start-SentinelServices
Write-Output "SENTINEL agent installed in $Current."
