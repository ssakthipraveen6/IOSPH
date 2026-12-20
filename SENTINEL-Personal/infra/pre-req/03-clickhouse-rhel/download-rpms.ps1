param(
    [string]$Version = "23.3.16.7",
    [string]$Arch = "x86_64",
    [string]$OutDir = (Join-Path $PSScriptRoot "rpms")
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$BaseUrl = "https://packages.clickhouse.com/rpm/lts"
$Packages = @(
    "clickhouse-common-static-$Version.$Arch.rpm",
    "clickhouse-server-$Version.$Arch.rpm",
    "clickhouse-client-$Version.$Arch.rpm",
    "clickhouse-keeper-$Version.$Arch.rpm"
)

foreach ($pkg in $Packages) {
    $dest = Join-Path $OutDir $pkg
    if (Test-Path $dest) {
        Write-Host "Already present: $pkg"
        continue
    }
    $url = "$BaseUrl/$pkg"
    Write-Host "Downloading $url ..."
    Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing
}

Write-Host "ClickHouse RPMs ready in: $OutDir"
