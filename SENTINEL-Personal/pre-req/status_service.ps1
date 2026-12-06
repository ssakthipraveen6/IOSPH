<#
.SYNOPSIS
  State of the four SENTINEL Windows services plus the API health check.
  Shortcut to pre-req\01-windows-services\sentinel.ps1 status.
#>
$ErrorActionPreference = "Stop"
& (Join-Path $PSScriptRoot "01-windows-services\sentinel.ps1") status @args
