param([string]$InstallDir = "C:\ProgramData\SENTINEL\agent")
$ErrorActionPreference = "Stop"
$Current = Join-Path $InstallDir "current"
foreach ($w in @("sentinel-otelcol-svc", "sentinel-probe-svc")) {
  $exe = Join-Path $Current ($w + ".exe")
  if (Test-Path $exe) {
    & $exe stop | Out-Null
    & $exe uninstall | Out-Null
  }
}
Write-Output "SENTINEL agent services removed. Files remain in $InstallDir."
