<#
.SYNOPSIS
  Download ClickHouse RHEL 9 RPMs, sentinel-1.0.0-win-offline.zip, and (optionally)
  pinned binaries from internal Artifactory onto a jumpserver for intranet deployment.
  Makes NO public internet calls.

.EXAMPLE
  # Basic run using Artifactory base URL (or set $env:ARTIFACTORY_TOKEN if auth is required)
  .\infra\deploy\download-offline-artifacts.ps1 `
    -ArtifactoryBaseUrl "https://artifactory.corp.local/artifactory" `
    -OutDir "C:\sentinel-offline"

.EXAMPLE
  # Custom Artifactory repo paths + SHA-256 check on the offline zip
  .\infra\deploy\download-offline-artifacts.ps1 `
    -ArtifactoryBaseUrl "https://artifactory.corp.local/artifactory" `
    -SentinelZipPath "sentinel-releases/sentinel-1.0.0-win-offline.zip" `
    -ClickHouseRepoPath "clickhouse-rpm-local/stable" `
    -OfflineZipSha256 "0C8FD020F79B2F2659830F71AEDCAB3A96D27CEC13E4D09DC919AE6BD364B4E5"
#>
param(
    [string]$ArtifactoryBaseUrl = "https://FILL-artifactory.your-domain/artifactory",
    [string]$ClickHouseRepoPath = "clickhouse-rpm/stable",
    [string]$SentinelZipPath = "sentinel/sentinel-1.0.0-win-offline.zip",
    [string]$BinariesRepoPath = "sentinel-deps",
    [string]$OutDir = "offline-artifacts",
    [string]$ClickHouseVersion = "23.3.16.7",
    [string]$OfflineZipSha256 = "",
    [string]$Token = $env:ARTIFACTORY_TOKEN,
    [switch]$IncludePinnedBinaries
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

if ($ArtifactoryBaseUrl -match "FILL-") {
    throw "Pass -ArtifactoryBaseUrl 'https://<your-artifactory-host>/artifactory' before running."
}

$Base = $ArtifactoryBaseUrl.TrimEnd("/")
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$RpmDir = Join-Path $OutDir "clickhouse-rpms"
New-Item -ItemType Directory -Force -Path $OutDir, $RpmDir | Out-Null

$Headers = @{}
if ($Token) {
    $Headers["X-JFrog-Art-Api"] = $Token
}

function Get-ArtifactoryFile([string]$RelativePath, [string]$Dest, [string]$ExpectedSha256 = "") {
    $Url = "$Base/$($RelativePath.TrimStart('/'))"
    if (Test-Path $Dest) {
        Write-Host "  [skip] already exists: $Dest"
    } else {
        Write-Host "  [get]  $Url"
        Invoke-WebRequest -Uri $Url -Headers $Headers -OutFile $Dest -UseBasicParsing
    }
    if ($ExpectedSha256 -and -not $ExpectedSha256.StartsWith("FILL")) {
        $actual = (Get-FileHash -Algorithm SHA256 $Dest).Hash.ToLower()
        if ($actual -ne $ExpectedSha256.ToLower()) {
            throw "SHA-256 mismatch for $Dest (expected $ExpectedSha256, got $actual)"
        }
        Write-Host "  [ok]   SHA-256 verified"
    }
}

Write-Host "=== 1. ClickHouse $ClickHouseVersion RPMs (from Artifactory) ==="
$rpms = @(
    "clickhouse-common-static-$ClickHouseVersion.x86_64.rpm",
    "clickhouse-server-$ClickHouseVersion.x86_64.rpm",
    "clickhouse-client-$ClickHouseVersion.x86_64.rpm",
    "clickhouse-keeper-$ClickHouseVersion.x86_64.rpm"
)
foreach ($rpm in $rpms) {
    Get-ArtifactoryFile "$($ClickHouseRepoPath.TrimEnd('/'))/$rpm" (Join-Path $RpmDir $rpm)
}

Write-Host "=== 2. SENTINEL offline bundle (from Artifactory) ==="
$ZipName = Split-Path -Leaf $SentinelZipPath
Get-ArtifactoryFile $SentinelZipPath (Join-Path $OutDir $ZipName) $OfflineZipSha256

if ($IncludePinnedBinaries) {
    Write-Host "=== 3. Pinned upstream binaries (from Artifactory: $BinariesRepoPath) ==="
    $Versions = Get-Content (Join-Path $Root "infra\deploy\versions.json") -Raw | ConvertFrom-Json
    $BinDir = Join-Path $OutDir "downloads"
    New-Item -ItemType Directory -Force -Path $BinDir | Out-Null

    $OtelVer = $Versions.otelcol_contrib
    $VmVer = $Versions.victoriametrics
    $JaVer = $Versions.otel_javaagent

    $bins = @(
        "otelcol-contrib_${OtelVer}_windows_amd64.tar.gz",
        "otelcol-contrib_${OtelVer}_linux_amd64.rpm",
        "WinSW-x64.exe",
        "victoria-metrics-windows-amd64-$VmVer.zip",
        "vmutils-windows-amd64-$VmVer.zip"
    )
    if ($JaVer) {
        $bins += "opentelemetry-javaagent-$JaVer.jar"
    }
    foreach ($name in $bins) {
        Get-ArtifactoryFile "$($BinariesRepoPath.TrimEnd('/'))/$name" (Join-Path $BinDir $name) $Versions.sha256.$name
    }
}

Write-Host ""
Write-Host "Done. Artifacts saved in: $(Resolve-Path $OutDir)"
