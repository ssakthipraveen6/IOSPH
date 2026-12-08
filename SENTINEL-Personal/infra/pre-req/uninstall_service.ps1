<#
.SYNOPSIS
  Uninstall SENTINEL Windows services. Shortcut to pre-req\01-windows-services\uninstall.ps1.
  Keeps config, data and logs.
#>
$ErrorActionPreference = "Stop"
& (Join-Path $PSScriptRoot "01-windows-services\uninstall.ps1") @args
