# SENTINEL prerequisites (`pre-req/`)

Every script and file you run **before or while installing** SENTINEL lives here, in the
order you use them. Day-2 operations (backups, bundle build, version pins) stay in `deploy/`.

| Step | Folder | What it does | Run on |
| --- | --- | --- | --- |
| 1 | `01-windows-services/` | `install.ps1`, `upgrade.ps1`, `uninstall.ps1`, `sentinel.ps1` (start/stop/status/logs) and the WinSW XML for `victoriametrics`, `otelcol-gateway`, `sentinel-api`, `sentinel-worker`. `tests/install.Tests.ps1` is the Pester check. | Both SENTINEL Windows VMs |
| 2 | `02-agent-and-probe/` | Agent rollout: `ansible/` (Linux, `site.yml`, `rollback.yml`) and `windows/` (`Install-SentinelAgent.ps1`, `Invoke-Wave.ps1`, `Uninstall-SentinelAgent.ps1`). README has the full wave procedure. | Each monitored host |
| 3 | `03-clickhouse-rhel/` | `install-rhel.sh`, `clickhouse.env.example`, `config.d/`, `users.d/`, Keeper template, `backup.sh`. | 2 ClickHouse RHEL 9 VMs + Keeper VM |
| 4 | `04-postgres-pg_stat_statements/` | `setup_pg_stat_statements.sql`: `sentinel_ro` role and `pg_stat_statements` for the Databases view. | Each monitored PostgreSQL 16 |
| 5 | `05-certs-and-iis/` | Where the CA bundle, TLS cert and CyberArk client cert go, and the Avi VIP layout. | SENTINEL VMs, agent hosts, Avi |
| 6 | `06-chatops/` | Optional Slack or Teams cards with Acknowledge / Approve / Reject buttons: app setup, callback URL, settings. | Slack/Teams admin, SENTINEL VMs |

Shortcuts in this folder (Administrator PowerShell, from the unpacked bundle root):

```powershell
.\pre-req\install_service.ps1        # = 01-windows-services\install.ps1 (passes any flags on)
.\pre-req\status_service.ps1         # = 01-windows-services\sentinel.ps1 status
.\pre-req\uninstall_service.ps1      # = 01-windows-services\uninstall.ps1
```

`deploy\build-bundle.ps1` copies this whole folder into the offline bundle, and
`install.ps1` copies it to `C:\sentinel\current\pre-req`.
