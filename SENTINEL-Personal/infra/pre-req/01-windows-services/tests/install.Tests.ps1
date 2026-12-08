# Works with the Pester 3.4 built into Windows PowerShell 5.1 and with Pester 5:
# plain throws instead of Should, whose syntax differs between the two.
Describe "SENTINEL Windows deployment scripts" {
    It "parses cleanly in PowerShell 5.1 with no syntax errors" {
        $scripts = @(
            (Join-Path $PSScriptRoot "..\install.ps1"),
            (Join-Path $PSScriptRoot "..\upgrade.ps1"),
            (Join-Path $PSScriptRoot "..\uninstall.ps1"),
            (Join-Path $PSScriptRoot "..\sentinel.ps1"),
            (Join-Path $PSScriptRoot "..\..\..\deploy\build-bundle.ps1")
        )
        foreach ($s in $scripts) {
            if (-not (Test-Path $s)) { throw "missing script: $s" }
            $errors = $null
            [System.Management.Automation.Language.Parser]::ParseFile($s, [ref]$null, [ref]$errors) | Out-Null
            if ($errors.Count -ne 0) {
                throw ("{0}: {1}" -f $s, (($errors | ForEach-Object { "line $($_.Extent.StartLineNumber): $($_.Message)" }) -join "; "))
            }
        }
    }

    It "never writes secrets to Machine or User environment variables" {
        $content = Get-Content (Join-Path $PSScriptRoot "..\install.ps1") -Raw
        if ($content -match "SetEnvironmentVariable") { throw "install.ps1 calls SetEnvironmentVariable" }
    }
}
