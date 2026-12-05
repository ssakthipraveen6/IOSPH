# Runs the victoria backup now (the installer also schedules it nightly as a Windows task).
# Writes <SENTINEL_ARCHIVE_DIR>\backups\victoria\backup-status.json, read by the backup_status job.
param([string]$Root = "C:\sentinel")
$ErrorActionPreference = "Stop"
Push-Location (Join-Path $Root "current\backend")
try {
    & (Join-Path $Root "current\venv\Scripts\python.exe") -m sentinel.cli backup victoria
    exit $LASTEXITCODE
} finally { Pop-Location }
