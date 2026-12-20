<#
.SYNOPSIS
  Installs or upgrades SENTINEL on one Windows VM (run it on both VMs).

.DESCRIPTION
  Run from the unpacked offline bundle, as Administrator:

    .\pre-req\01-windows-services\install.ps1                      # first VM
    .\pre-req\01-windows-services\install.ps1 -SkipMigrations      # second VM (optional; migrations are idempotent)

  First run: if C:\sentinel\config\sentinel.env does not exist, the template is copied
  there and the script stops so you can fill it in. Run it again afterwards.

  Steps: prerequisites -> folders -> release copy -> offline venv -> binaries ->
  setup check (every blank listed) -> database migrations -> gateway config ->
  four WinSW services -> start -> doctor.

  No secret is written to disk or to machine/user environment variables. Services
  fetch secrets from CyberArk at start (see sentinel.launch).
#>
param(
    [string]$Root = "C:\sentinel",
    [string]$PythonExe = "C:\Program Files\Python312\python.exe",
    [switch]$SkipMigrations,
    [switch]$SkipStart,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$BundleRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Services = @("victoriametrics", "otelcol-gateway", "sentinel-api", "sentinel-worker")

function Step([string]$Text) { Write-Host ""; Write-Host "==> $Text" -ForegroundColor Cyan }

# --- 1. Prerequisites -------------------------------------------------------
Step "Checking prerequisites"
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script as Administrator."
}
if (-not (Test-Path $PythonExe)) {
    throw "Python 3.12 not found at $PythonExe. Install Python 3.12 (all users) or pass -PythonExe."
}
$pyVer = & $PythonExe -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($pyVer -ne "3.12") { throw "Python 3.12 is required, found $pyVer at $PythonExe." }
foreach ($need in @("wheels", "backend", "ui-dist", "config", "bin\otelcol-contrib.exe", "bin\victoria-metrics-prod.exe", "bin\vmbackup-prod.exe", "bin\WinSW-x64.exe")) {
    if (-not (Test-Path (Join-Path $BundleRoot $need))) { throw "Bundle is incomplete: $need missing. Rebuild with deploy\build-bundle.ps1." }
}

# --- 2. Folders and config file --------------------------------------------
Step "Creating folders under $Root"
$Dirs = @{
    Config = Join-Path $Root "config"; Bin = Join-Path $Root "bin"; Data = Join-Path $Root "data"
    Logs = Join-Path $Root "logs"; Services = Join-Path $Root "services"; Inventory = Join-Path $Root "inventory"
}
foreach ($d in $Dirs.Values) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
# CyberArk names (app_id, safe, object) for every secret. Kept here, outside "current", so an
# upgrade never replaces your filled-in copy; sentinel.env points SENTINEL_SECRETS_FILE here.
$SecretsFile = Join-Path $Dirs.Config "secrets.yaml"
if (-not (Test-Path $SecretsFile)) {
    Copy-Item (Join-Path $BundleRoot "config\secrets.yaml") $SecretsFile
    Write-Host "Created $SecretsFile from the bundle: set app_id and safe for your CyberArk." -ForegroundColor Yellow
}
$EnvFile = Join-Path $Dirs.Config "sentinel.env"
if (-not (Test-Path $EnvFile)) {
    Copy-Item (Join-Path $BundleRoot "config\sentinel.env.example") $EnvFile
    Write-Host "Created $EnvFile from the template." -ForegroundColor Yellow
    Write-Host "Fill in every line marked FILL, then run this script again." -ForegroundColor Yellow
    exit 2
}
if (-not (Get-ChildItem -Path $Dirs.Inventory -Filter *.yaml -Recurse -ErrorAction SilentlyContinue)) {
    Write-Host "Inventory folder $($Dirs.Inventory) is empty: copy your app YAML files and shared.yaml there (or point SENTINEL_INVENTORY_DIR to your Git checkout)." -ForegroundColor Yellow
}

# --- 3. Stop running services (upgrade) -------------------------------------
Step "Stopping SENTINEL services if they are running"
foreach ($svc in @("sentinel-worker", "sentinel-api", "otelcol-gateway", "victoriametrics")) {
    if (Get-Service -Name $svc -ErrorAction SilentlyContinue) { Stop-Service -Name $svc -Force -ErrorAction SilentlyContinue }
}

# --- 4. Release copy (current / previous) -----------------------------------
Step "Copying the release"
$Current = Join-Path $Root "current"
$Previous = Join-Path $Root "previous"
if (Test-Path $Current) {
    if (Test-Path $Previous) { Remove-Item -Recurse -Force $Previous }
    Move-Item $Current $Previous
}
New-Item -ItemType Directory -Force -Path $Current | Out-Null
foreach ($part in @("backend", "ui-dist", "deploy", "pre-req", "config")) {
    Copy-Item -Recurse -Force (Join-Path $BundleRoot $part) (Join-Path $Current $part)
}
foreach ($exe in @("otelcol-contrib.exe", "victoria-metrics-prod.exe", "vmbackup-prod.exe", "WinSW-x64.exe")) {
    Copy-Item -Force (Join-Path $BundleRoot "bin\$exe") (Join-Path $Dirs.Bin $exe)
}

# --- 5. Offline virtual environment -----------------------------------------
Step "Installing Python packages (offline)"
$Venv = Join-Path $Current "venv"
& $PythonExe -m venv $Venv
if ($LASTEXITCODE -ne 0) { throw "python -m venv failed" }
$VenvPy = Join-Path $Venv "Scripts\python.exe"
& $VenvPy -m pip install --no-index --find-links (Join-Path $BundleRoot "wheels") (Join-Path $Current "backend")
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

# Non-secret settings for the commands below (this process only).
foreach ($line in Get-Content $EnvFile) {
    $t = $line.Trim()
    if ($t -and -not $t.StartsWith("#") -and $t.Contains("=")) {
        $k, $v = $t.Split("=", 2)
        Set-Item -Path ("Env:" + $k.Trim()) -Value $v.Trim().Trim('"').Trim("'")
    }
}
$env:SENTINEL_CONFIG_FILE = $EnvFile
function Invoke-Sentinel([string[]]$CliArgs) {
    Push-Location (Join-Path $Current "backend")
    try { & $VenvPy -m sentinel.cli @CliArgs | Out-Host; return $LASTEXITCODE } finally { Pop-Location }
}

# --- 6. Setup check: every blank, placeholder and missing secret ------------
Step "Checking sentinel.env, the inventory and secrets"
$rc = Invoke-Sentinel @("setup-check")
if ($rc -ne 0 -and -not $Force) {
    throw "Setup check found blanks (listed above). Fill them in and run again, or pass -Force to install anyway."
}

# --- 7. Database migrations ---------------------------------------------------
if (-not $SkipMigrations) {
    Step "Running database migrations"
    Push-Location (Join-Path $Current "backend")
    try {
        & $VenvPy -m alembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "alembic upgrade failed" }
    } finally { Pop-Location }
}

# --- 8. Gateway config ------------------------------------------------------
Step "Rendering the gateway config"
$rc = Invoke-Sentinel @("render-gateway", "--out", (Join-Path $Dirs.Config "gateway.yaml"))
if ($rc -ne 0) { throw "render-gateway failed" }

# --- 9. WinSW services --------------------------------------------------------
Step "Registering Windows services"
foreach ($svc in $Services) {
    $xml = (Get-Content (Join-Path $PSScriptRoot "$svc.xml") -Raw) `
        -replace "%SENTINEL_HOME%", $Current `
        -replace "%SENTINEL_CONFIG_FILE%", $EnvFile `
        -replace "%SENTINEL_LOG_DIR%", $Dirs.Logs
    $wrapper = Join-Path $Dirs.Services "$svc.exe"
    Copy-Item -Force (Join-Path $Dirs.Bin "WinSW-x64.exe") $wrapper
    [System.IO.File]::WriteAllText((Join-Path $Dirs.Services "$svc.xml"), $xml, (New-Object System.Text.UTF8Encoding($false)))
    if (-not (Get-Service -Name $svc -ErrorAction SilentlyContinue)) {
        & $wrapper install
        if ($LASTEXITCODE -ne 0) { throw "Could not register service $svc" }
    } else {
        & $wrapper refresh | Out-Null
    }
}

# --- 10. Nightly backups (Windows scheduled tasks, run as SYSTEM) -----------
Step "Scheduling nightly backups"
$site = (Get-Content $EnvFile | Where-Object { $_ -match '^\s*SENTINEL_SITE\s*=' } | ForEach-Object { ($_ -split '=', 2)[1].Trim() }) | Select-Object -First 1
$targets = @("victoria")
if ($site -ne "site2") { $targets = @("postgres", "victoria") }  # PostgreSQL is shared: back it up from site1 only
foreach ($t in $targets) {
    $name = "SENTINEL backup $t"
    $action = New-ScheduledTaskAction -Execute $VenvPy -Argument "-m sentinel.cli backup $t" -WorkingDirectory (Join-Path $Current "backend")
    $at = if ($t -eq "postgres") { "01:00" } else { "01:45" }
    $trigger = New-ScheduledTaskTrigger -Daily -At $at
    $principalTask = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $principalTask -Force | Out-Null
    Write-Host "  $name daily at $at"
}

# --- 11. Start and check ------------------------------------------------------
if (-not $SkipStart) {
    Step "Starting services"
    foreach ($svc in $Services) {
        Start-Service -Name $svc
        Start-Sleep -Seconds 3
        $s = Get-Service -Name $svc
        if ($s.Status -ne "Running") { throw "$svc did not start; see $($Dirs.Logs)\$svc.err.log" }
        Write-Host "  $svc running"
    }
    Step "Running sentinel doctor"
    Invoke-Sentinel @("doctor") | Out-Null
}

Write-Host ""
Write-Host "SENTINEL installed in $Current." -ForegroundColor Green
Write-Host "Services run as LocalSystem by default. To use a service account (needs the CyberArk client"
Write-Host "certificate and the right to restart otelcol-gateway), run: sc.exe config <service> obj= <account> password= <...>"
Write-Host "Rollback: .\pre-req\01-windows-services\upgrade.ps1 -Rollback"
