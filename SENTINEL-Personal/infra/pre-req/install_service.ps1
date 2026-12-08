<#
.SYNOPSIS
  Install SENTINEL Windows services. Shortcut to pre-req\01-windows-services\install.ps1.
.EXAMPLE
  .\pre-req\install_service.ps1                  # first VM
  .\pre-req\install_service.ps1 -SkipMigrations  # second VM
#>
$ErrorActionPreference = "Stop"
& (Join-Path $PSScriptRoot "01-windows-services\install.ps1") @args
