# SENTINEL Offline Deployment Guide

## Building the Offline Windows Bundle
Run from repo root on a build machine with internet/artifactory access:
```powershell
.\infra\deploy\build-bundle.ps1 -OutDir dist-bundle -Version 1.0.0
```
Pinned component versions are recorded in `infra/deploy/versions.json`.

## Installing on Windows Server (Offline)

Prerequisites on each Windows VM: Python 3.12 (all users, `C:\Program Files\Python312`),
the TLS and CyberArk client certificates in `C:\sentinel\certs`, and the inventory YAML
files in `C:\sentinel\inventory` (your Git checkout).

1. Unpack `sentinel-<version>-win-offline.zip` and, as Administrator, run:
   ```powershell
   .\pre-req\01-windows-services\install.ps1
   ```
   The first run creates `C:\sentinel\config\sentinel.env` from the template and stops.
2. Fill in every `FILL` in `sentinel.env`. Only names of CyberArk secrets go there, never values.
3. Run `install.ps1` again. It checks everything with `sentinel setup-check` and stops with a
   list if anything is still blank. Then it runs the database migrations, renders
   `gateway.yaml`, registers and starts four services (`victoriametrics`, `otelcol-gateway`,
   `sentinel-api`, `sentinel-worker`) and runs `sentinel doctor`.
4. On the second VM use the same steps with `SENTINEL_SITE=site2` (`-SkipMigrations` is optional).

Layout: `C:\sentinel\{current,previous,bin,services,config,data,logs,inventory}`.

## Running as services (one command)

`install.ps1` registers the four parts as Windows services that start automatically at boot and
restart after a failure. Control them together, as Administrator:
```powershell
.\pre-req\01-windows-services\sentinel.ps1 start     # VictoriaMetrics, gateway, API, worker, in that order
.\pre-req\01-windows-services\sentinel.ps1 stop      # the reverse order
.\pre-req\01-windows-services\sentinel.ps1 restart
.\pre-req\01-windows-services\sentinel.ps1 status    # each service plus the API health check
.\pre-req\01-windows-services\sentinel.ps1 logs      # last 40 lines of each error log
```

Without services (a test VM or a laptop), one command starts every part in the foreground;
Ctrl+C stops them all:
```powershell
C:\sentinel\current\venv\Scripts\sentinel-launch --env C:\sentinel\config\sentinel.env all
sentinel-launch --env sentinel.env --only api,worker all    # just these parts
```
VictoriaMetrics and the gateway are skipped, with a note, when their programs are not installed.

Every service fetches its secrets from CyberArk when it starts and hands them only to its own
process (the gateway's ingest token, ClickHouse, VictoriaMetrics and database passwords; the
VictoriaMetrics password goes in by env flag, never on the command line). Nothing is written
to disk or to machine/user environment variables. A secret name with no entry in
`config\secrets.yaml` is read from `SENTINEL_CCP_DEFAULT_APP_ID` / `SENTINEL_CCP_DEFAULT_SAFE`.

Check at any time: `sentinel setup-check` (add `--fetch` to also read each secret) and
`sentinel doctor`.

## Upgrading and Rolling Back
```powershell
.\pre-req\01-windows-services\upgrade.ps1            # from the new bundle; keeps the running release as 'previous'
.\pre-req\01-windows-services\upgrade.ps1 -Rollback  # back to 'previous'
.\pre-req\01-windows-services\uninstall.ps1          # removes services and program files, keeps config/data/logs
```

## Gateway config follows the Features page

The worker on each VM re-renders `C:\sentinel\config\gateway.yaml` every minute from the
inventory and the admin switches. When the result differs it validates the new file with
`otelcol-contrib validate`, keeps the old one as `gateway.yaml.prev`, swaps the new one in
and runs `SENTINEL_GATEWAY_RESTART_COMMAND` (default: `Restart-Service -Name otelcol-gateway`).
A file that fails validation is never swapped in.

The worker's service account needs the right to restart the `otelcol-gateway` service, for
example: `sc.exe sdset otelcol-gateway` with start/stop rights for that account, granted once
by the server team. Each change is in the audit trail (`gateway.config`) and in the metric
`sentinel_gateway_config_ok`.

## ClickHouse log store (RHEL 9)

On each of the three Linux VMs, as root:
1. Copy `pre-req/03-clickhouse-rhel/clickhouse.env.example` to `/etc/sentinel/clickhouse.env` and fill
   in every `FILL`: `ROLE=keeper` on the coordinator VM, `ROLE=replica` with
   `REPLICA_NAME=ch1` / `ch2` on the two log VMs.
2. Put the TLS files in `/etc/clickhouse-server/certs/` (keeper: `/etc/clickhouse-keeper/certs/`):
   `server.crt`, `server.key`, `ca.crt`, and the CyberArk client certificate in `/etc/sentinel/certs/`.
3. Run `pre-req/03-clickhouse-rhel/install-rhel.sh` on the keeper first, then on ch1 and ch2.

It installs the packages (internal dnf repo, or `RPM_DIR`), reads the `sentinel_ro` and
`sentinel_rw` passwords from CyberArk and stores only their SHA-256 hashes, writes the
cluster, keeper and replica settings, and schedules the nightly backup to the NAS on ch1.
The `default` user only accepts connections from the host itself.

## TLS on the ingest path

The gateway listens on HTTPS 4318 with `SENTINEL_TLS_CERTFILE` / `SENTINEL_TLS_KEYFILE`
(or `SENTINEL_GATEWAY_TLS_*`). Agents use the operating system's trust store, so the
certificate must chain to your corporate CA. On Avi, the ingest pool must use SSL to the
backend (port 4318) so the token stays encrypted end to end. Avi request-log syslog (5514) is
plain TCP inside the network.

## Kubernetes collectors

`sentinel` renders Helm values for the `open-telemetry/opentelemetry-collector` chart (one
daemonset for nodes, pods and logs; one deployment for cluster metrics and events). Before
installing, create the Kubernetes Secret `sentinel-ingest-token` (key `token`) in the collector
namespace from CyberArk, e.g. with the CyberArk Secrets Provider for Kubernetes. Set
`SENTINEL_K8S_COLLECTOR_IMAGE` to your registry mirror if clusters cannot pull from Docker Hub.

## Nightly backups

`install.ps1` registers Windows scheduled tasks (run as SYSTEM):
- `SENTINEL backup postgres` (site1 only, 01:00): `pg_dump` (needs the PostgreSQL 16 client,
  `SENTINEL_PG_DUMP_BIN`), 14 kept.
- `SENTINEL backup victoria` (each VM, 01:45): `vmbackup` of that VM's copy, 7 kept.
ClickHouse is backed up from ch1 at 01:30 (7 kept). Plan NAS space for 7 full log backups
(about 1.5 TB each at 50 GB/day and 30 days). Each writes `backups\<name>\backup-status.json`,
which turns the backup component red when a backup is missing, failed or older than 26 hours.
