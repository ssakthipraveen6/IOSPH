param(
    [string]$OutDir = "dist-bundle",
    [string]$Version = "1.0.0"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Stage = Join-Path $OutDir ("sentinel-" + $Version)

if (Test-Path $Stage) {
    Remove-Item -Recurse -Force $Stage
}
New-Item -ItemType Directory -Force -Path $Stage | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $Stage "wheels") | Out-Null

Write-Host "Building frontend..."
Push-Location (Join-Path $Root "frontend")
npm ci
npm run build
Pop-Location
Copy-Item -Recurse -Force (Join-Path $Root "frontend\dist") (Join-Path $Stage "ui-dist")

Write-Host "Downloading backend wheels for offline install..."
$Pip = Join-Path $Root "backend\.venv\Scripts\pip.exe"
if (-not (Test-Path $Pip)) { $Pip = "pip" }
# Builds the sentinel wheel and downloads every dependency wheel for offline install.
& $Pip wheel (Join-Path $Root "backend") -w (Join-Path $Stage "wheels")
if ($LASTEXITCODE -ne 0) { throw "pip wheel failed" }

Copy-Item -Recurse -Force (Join-Path $Root "backend\sentinel") (Join-Path $Stage "backend\sentinel")
Get-ChildItem -Path (Join-Path $Stage "backend\sentinel") -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Copy-Item -Recurse -Force (Join-Path $Root "backend\migrations") (Join-Path $Stage "backend\migrations")
Copy-Item -Force (Join-Path $Root "backend\pyproject.toml") (Join-Path $Stage "backend\pyproject.toml")
Copy-Item -Force (Join-Path $Root "backend\alembic.ini") (Join-Path $Stage "backend\alembic.ini")
Copy-Item -Recurse -Force (Join-Path $Root "infra\deploy") (Join-Path $Stage "deploy")
Copy-Item -Recurse -Force (Join-Path $Root "infra\pre-req") (Join-Path $Stage "pre-req")
Copy-Item -Recurse -Force (Join-Path $Root "config") (Join-Path $Stage "config")
Remove-Item -Force (Join-Path $Stage "config\secrets.local.env") -ErrorAction SilentlyContinue
if (Test-Path (Join-Path $Root "inventory")) {
  Copy-Item -Recurse -Force (Join-Path $Root "inventory") (Join-Path $Stage "inventory")
}

# ---------------------------------------------------------------------------
# Agent bundles (otelcol-contrib + sentinel-probe + WinSW), checked by SHA-256
# ---------------------------------------------------------------------------
$Versions = Get-Content (Join-Path $Root "infra\deploy\versions.json") -Raw | ConvertFrom-Json
$OtelVer = $Versions.otelcol_contrib
$Downloads = Join-Path $OutDir "downloads"
New-Item -ItemType Directory -Force -Path $Downloads | Out-Null

function Get-Pinned([string]$Url, [string]$Name) {
  $expected = $Versions.sha256.$Name
  if (-not $expected) { throw "No SHA-256 for $Name in infra\deploy\versions.json" }
  if ($expected.StartsWith("FILL")) { throw "checksum not set for $Name in infra\deploy\versions.json" }
  $dest = Join-Path $Downloads $Name
  if (-not (Test-Path $dest)) { Invoke-WebRequest -Uri $Url -OutFile $dest -UseBasicParsing }
  $actual = (Get-FileHash -Algorithm SHA256 $dest).Hash.ToLower()
  if ($actual -ne $expected.ToLower()) { Remove-Item -Force $dest; throw "SHA-256 mismatch for $Name (got $actual)" }
  return $dest
}

$OtelBase = "https://github.com/open-telemetry/opentelemetry-collector-releases/releases/download/v$OtelVer"
if ($env:SENTINEL_DOWNLOAD_MIRROR) { $OtelBase = "$($env:SENTINEL_DOWNLOAD_MIRROR)/otelcol/v$OtelVer" }
$WinTgz = Get-Pinned "$OtelBase/otelcol-contrib_${OtelVer}_windows_amd64.tar.gz" "otelcol-contrib_${OtelVer}_windows_amd64.tar.gz"
$LinRpm = Get-Pinned "$OtelBase/otelcol-contrib_${OtelVer}_linux_amd64.rpm" "otelcol-contrib_${OtelVer}_linux_amd64.rpm"
$WinSWBase = "https://github.com/winsw/winsw/releases/download/$($Versions.winsw)"
if ($env:SENTINEL_DOWNLOAD_MIRROR) { $WinSWBase = "$($env:SENTINEL_DOWNLOAD_MIRROR)/winsw/$($Versions.winsw)" }
$WinSW = Get-Pinned "$WinSWBase/WinSW-x64.exe" "WinSW-x64.exe"

# sentinel-probe: a zipapp for RHEL (system python3) and a single exe for Windows.
$ProbeBuild = Join-Path $OutDir "probe-build"
if (Test-Path $ProbeBuild) { Remove-Item -Recurse -Force $ProbeBuild }
New-Item -ItemType Directory -Force -Path $ProbeBuild | Out-Null
Copy-Item -Recurse -Force (Join-Path $Root "probe\sentinel_probe") (Join-Path $ProbeBuild "sentinel_probe")
Get-ChildItem -Recurse -Directory -Filter "__pycache__" $ProbeBuild | Remove-Item -Recurse -Force
$Py = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { $Py = "python" }
& $Py -m zipapp $ProbeBuild -m "sentinel_probe.__main__:main" -p "/usr/bin/env python3" -o (Join-Path $ProbeBuild "sentinel-probe.pyz")
if ($LASTEXITCODE -ne 0) { throw "zipapp failed" }
# PyInstaller is a build-machine tool only (pip install pyinstaller); it is not shipped.
& $Py -m PyInstaller --onefile --name sentinel-probe --paths $ProbeBuild --distpath (Join-Path $ProbeBuild "dist") --workpath (Join-Path $ProbeBuild "work") --specpath $ProbeBuild (Join-Path $ProbeBuild "sentinel_probe\__main__.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed (pip install pyinstaller on the build machine)" }

$AgentWin = Join-Path $Stage "agent-windows"
$AgentLin = Join-Path $Stage "agent-linux"
New-Item -ItemType Directory -Force -Path $AgentWin, $AgentLin | Out-Null
tar -xzf $WinTgz -C $AgentWin otelcol-contrib.exe
if ($LASTEXITCODE -ne 0) { throw "Could not extract otelcol-contrib.exe" }
Copy-Item -Force $WinSW (Join-Path $AgentWin "WinSW-x64.exe")
Copy-Item -Force (Join-Path $ProbeBuild "dist\sentinel-probe.exe") (Join-Path $AgentWin "sentinel-probe.exe")
Copy-Item -Force $LinRpm (Join-Path $AgentLin "otelcol-contrib.rpm")
Copy-Item -Force (Join-Path $ProbeBuild "sentinel-probe.pyz") (Join-Path $AgentLin "sentinel-probe.pyz")
Copy-Item -Recurse -Force (Join-Path $Root "infra\pre-req\02-agent-and-probe") (Join-Path $Stage "agents")

# OpenTelemetry Java agent for phase 2 tracing. Bundled only once its SHA-256 is filled in
# deploy\versions.json; the install folders are C:\sentinel\agent and /opt/sentinel/agent.
$JaVer = $Versions.otel_javaagent
$JaName = "opentelemetry-javaagent-$JaVer.jar"
$JaSha = $Versions.sha256.$JaName
if ($JaVer) {
  if ($JaSha -and $JaSha.StartsWith("FILL")) {
    throw "checksum not set for $JaName in infra\deploy\versions.json"
  }
  $JaBase = "https://github.com/open-telemetry/opentelemetry-java-instrumentation/releases/download/v$JaVer"
  if ($env:SENTINEL_DOWNLOAD_MIRROR) { $JaBase = "$($env:SENTINEL_DOWNLOAD_MIRROR)/otel-javaagent/v$JaVer" }
  $Ja = Get-Pinned "$JaBase/opentelemetry-javaagent.jar" $JaName
  Copy-Item -Force $Ja (Join-Path $AgentWin "opentelemetry-javaagent.jar")
  Copy-Item -Force $Ja (Join-Path $AgentLin "opentelemetry-javaagent.jar")
}

# Server binaries for install.ps1: gateway collector (same version as the agents),
# VictoriaMetrics and WinSW.
$ServerBin = Join-Path $Stage "bin"
New-Item -ItemType Directory -Force -Path $ServerBin | Out-Null
tar -xzf $WinTgz -C $ServerBin otelcol-contrib.exe
if ($LASTEXITCODE -ne 0) { throw "Could not extract otelcol-contrib.exe for the gateway" }
$VmVer = $Versions.victoriametrics
$VmBase = "https://github.com/VictoriaMetrics/VictoriaMetrics/releases/download/$VmVer"
if ($env:SENTINEL_DOWNLOAD_MIRROR) { $VmBase = "$($env:SENTINEL_DOWNLOAD_MIRROR)/victoriametrics/$VmVer" }
$VmZip = Get-Pinned "$VmBase/victoria-metrics-windows-amd64-$VmVer.zip" "victoria-metrics-windows-amd64-$VmVer.zip"
$VmTmp = Join-Path $Downloads "vm-extract"
if (Test-Path $VmTmp) { Remove-Item -Recurse -Force $VmTmp }
Expand-Archive -Path $VmZip -DestinationPath $VmTmp
Copy-Item -Force (Join-Path $VmTmp "victoria-metrics-windows-amd64-prod.exe") (Join-Path $ServerBin "victoria-metrics-prod.exe")
$VmUtilsZip = Get-Pinned "$VmBase/vmutils-windows-amd64-$VmVer.zip" "vmutils-windows-amd64-$VmVer.zip"
$VmUtilsTmp = Join-Path $Downloads "vmutils-extract"
if (Test-Path $VmUtilsTmp) { Remove-Item -Recurse -Force $VmUtilsTmp }
Expand-Archive -Path $VmUtilsZip -DestinationPath $VmUtilsTmp
Copy-Item -Force (Join-Path $VmUtilsTmp "vmbackup-windows-amd64-prod.exe") (Join-Path $ServerBin "vmbackup-prod.exe")
Copy-Item -Force $WinSW (Join-Path $ServerBin "WinSW-x64.exe")

$ZipPath = Join-Path $OutDir ("sentinel-" + $Version + "-win-offline.zip")
if (Test-Path $ZipPath) { Remove-Item -Force $ZipPath }
Compress-Archive -Path $Stage -DestinationPath $ZipPath
Write-Host ("Offline bundle created: " + $ZipPath)
