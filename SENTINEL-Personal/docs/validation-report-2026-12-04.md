# SENTINEL validation report, 2026-12-04
Run by: Antigravity (automated laptop validation)   Machines: L=Praveen's Windows laptop (`SENTINEL-Personal`) S=not available S2=not available R=not available   Build: working tree (post-Plan 12)

| ID | Result | Notes / numbers |
|----|--------|-----------------|
| L1 | PASS | `pip install -e ".[dev]"` succeeded; `sentinel.exe` and `sentinel-launch.exe` present in `backend\.venv\Scripts\` |
| L2 | PASS | `npm ci` exited `0` (`222` packages added, `0` vulnerabilities); `vite/8.4.1`, `vitest/5.1.2` |
| L3 | FAIL | Frontend passed (`tsc -b --noEmit` 0 errors, `vitest run` 37 files / 77 tests passed, `npm run build` succeeded in 286ms). Backend `pytest -q`: `488 passed, 2 skipped, 1 failed` (`tests/test_clickhouse_deploy.py::test_scripts_parse` -> `FileNotFoundError: [WinError 2]` because `bash` is not on Windows PATH); full output in Appendix A |
| L4 | SKIP | No PostgreSQL 16 instance running on this laptop (`localhost:5432` closed, no postgres Windows service) |
| L5 | PASS | With temporary staging/fake/env config (SQLite) and missing `victoriametrics`/`otelcol` binaries: printed `skipped victoriametrics`, `skipped gateway`, `started api`, `started worker`; `/api/health` returned `HTTP 401`; UI login as `dev`/`dev` loaded `/home`; shutdown took `0.28s` (`RC=0`) with `0` remaining `sentinel`/`victoria`/`otelcol` processes |
| L6 | PASS | `--only api` started only `api` (`HTTP 401` on `/api/health`, shutdown `0.31s`, `RC=0`); `--only api,web` exited `1` immediately with `--only: unknown part web (choose from victoriametrics, gateway, api, worker)` |
| L7 | PASS | Killing worker PID (`9716`) caused `worker stopped with exit code 1; stopping the rest` in `1.05s`, stopped `api` (`17696`), and exited with `RC=1` |
| L8 | PASS | `sentinel inventory check ..\inventory-example` exited `0` across all 17 apps (0 errors). `sentinel setup-check` reported `Inventory YAML: 115` (including `hosts/teamcity.ini: node group agents: 100 placeholder host(s)` and `jenkins.yaml: node group controllers: expected_count is 0`) |
| L9 | PASS | `sentinel agents render` generated `collector.yaml` and `probe.json` for both hosts with 0 errors: `tc-agent-001.example.internal` used Windows template (`windowseventlog/application`, `windowseventlog/system`), `jnk-jump-01.example.internal` used Linux template (`journald`); `_agent-test` removed |
| L10 | PASS | Duplicating `bb-jump-01.example.internal` under `[windows]` and `[linux]` in scratch `hosts/bitbucket.ini` and clicking **Reload now** showed `bitbucket.ini: bb-jump-01.example.internal listed under both [windows] and [linux]` and `bitbucket.yaml + hosts/bitbucket.ini (error)` while retaining Bitbucket's last good data; undoing and clicking **Reload now** cleared all errors |
| S1 | FAIL | `Invoke-Pester .\deploy\windows\tests\install.Tests.ps1` failed (`Passed: 0 Failed: 2`) on Windows PowerShell 5.1 with built-in Pester `3.4.0`: `'-Be'` / `'-Not'` are Pester 5 operators; full output in Appendix A |
| S2 | SKIP | Requires staging Windows VM (`S`), offline bundle, `sentinel.env`, and CyberArk CCP |
| S3 | SKIP | Requires staging Windows VM (`S`) with services installed |
| S4 | SKIP | Requires staging Windows VM (`S`) with services installed |
| S5 | SKIP | Requires staging Windows VM (`S`) with services installed |
| S6 | SKIP | Requires staging Windows VM (`S`) with WinSW services installed |
| S7 | SKIP | Requires staging Windows VM (`S`) reboot access |
| S8 | SKIP | Requires staging Windows VMs (`S`, `S2`) and NAS backup path |
| S9 | SKIP | Requires staging Windows VM (`S`) and release bundle |
| S10 | SKIP | Requires staging Windows VM (`S`) and CyberArk CCP |
| A1 | SKIP | Requires real staging Jenkins Operations Center and CyberArk API token |
| A2 | SKIP | Requires real staging Jenkins OC + VictoriaMetrics |
| A3 | SKIP | Requires real staging Bitbucket and CyberArk API token |
| A4 | SKIP | Requires real staging Artifactory and CyberArk API token |
| A5 | SKIP | Requires real staging Argo CD and CyberArk API token |
| A6 | SKIP | Requires real staging TeamCity and CyberArk API token |
| A7 | SKIP | Requires staging worker and real staging Argo CD |
| A8 | SKIP | Requires real staging app instances and licence endpoints |
| D1 | SKIP | Requires staging Windows VM (`S`) and target Windows/Linux hosts |
| D2 | SKIP | Requires live agent hosts reporting from `hosts/<app>.ini` |
| D3 | SKIP | Requires RHEL 9 ClickHouse VMs (`R`) and live agent host |
| D4 | SKIP | Requires `sentinel-worker` and `otelcol-gateway` running on staging VM (`S`) |
| I1 | SKIP | Requires staging AD/LDAP groups |
| I2 | SKIP | Requires staging ServiceNow integration |
| I3 | SKIP | Requires staging SMTP and on-call rota |
| I4 | SKIP | Requires internal AI API |
| I5 | SKIP | Requires staging alerting + maintenance window flow |

## Answers to the open questions
1. Jenkins OC controller fields (A1): Not run (`SKIP` — requires real staging Jenkins Operations Center).
2. Bitbucket full count time (A3): Not run (`SKIP` — requires real staging Bitbucket).
3. Artifactory replications response shape (A4): Not run (`SKIP` — requires real staging Artifactory).
4. `sentinel.ps1` in Windows PowerShell 5.1 (S3): Not run (`SKIP` — requires staging Windows VM `S` with services installed; note that `S1` Pester syntax check failed under built-in Pester `3.4.0` because `install.Tests.ps1` uses Pester 5 `Should -Be` / `Should -Not` syntax).

## Appendix A: full output of every FAIL

### L3 (`cd backend && .\.venv\Scripts\python.exe -m pytest -q`)
```text
........................................................................ [ 14%]
........................................................................ [ 29%]
.......................s................................................ [ 43%]
........................................................................ [ 58%]
........................................................................ [ 73%]
.....................F.................................................. [ 87%]
...................................................s.......              [100%]
================================== FAILURES ===================================
_____________________________ test_scripts_parse ______________________________

    def test_scripts_parse():
        for script in ("install-rhel.sh", "backup.sh"):
>           subprocess.run(["bash", "-n", str(CH / script)], check=True)

tests\test_clickhouse_deploy.py:12: 
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _
C:\Users\sspra\AppData\Local\Programs\Python\Python312\Lib\subprocess.py:548: in run
    with Popen(*popenargs, **kwargs) as process:
         ^^^^^^^^^^^^^^^^^^^^^^^^^^^
C:\Users\sspra\AppData\Local\Programs\Python\Python312\Lib\subprocess.py:1026: in __init__
    self._execute_child(args, executable, preexec_fn, close_fds,
...
E   FileNotFoundError: [WinError 2] The system cannot find the file specified

C:\Users\sspra\AppData\Local\Programs\Python\Python312\Lib\subprocess.py:1538: FileNotFoundError
=========================== short test summary info ===========================
FAILED tests/test_clickhouse_deploy.py::test_scripts_parse - FileNotFoundErro...
1 failed, 488 passed, 2 skipped, 3 warnings in 205.12s (0:03:25)
```

### S1 (`Invoke-Pester .\deploy\windows\tests\install.Tests.ps1`)
```text
Describing SENTINEL Windows deployment scripts
 [-] parses cleanly in PowerShell 5.1 with no syntax errors 647ms
   RuntimeException: '-Be' is not a valid Should operator.
   at Get-TestResult, C:\Program Files\WindowsPowerShell\Modules\Pester\3.4.0\Functions\Assertions\Should.ps1: line 42
   at <ScriptBlock>, C:\Users\sspra\OneDrive\Desktop\iosph2\SENTINEL-Personal\deploy\windows\tests\install.Tests.ps1: line 13
 [-] never writes secrets to Machine or User environment variables 261ms
   RuntimeException: '-Not' is not a valid Should operator.
   at Get-TestResult, C:\Program Files\WindowsPowerShell\Modules\Pester\3.4.0\Functions\Assertions\Should.ps1: line 42
   at <ScriptBlock>, C:\Users\sspra\OneDrive\Desktop\iosph2\SENTINEL-Personal\deploy\windows\tests\install.Tests.ps1: line 19
Tests completed in 909ms
Passed: 0 Failed: 2 Skipped: 0 Pending: 0 Inconclusive: 0
```
