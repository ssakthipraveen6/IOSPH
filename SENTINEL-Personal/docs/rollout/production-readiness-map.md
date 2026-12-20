# SENTINEL production readiness: what to change, file by file, line by line

> **Reference maps:** Every function and its use: see [Details.md](../architecture/Details.md); every view and the code behind it: see [views-and-files-map.md](../architecture/views-and-files-map.md).

Every file below ships **with real keys and placeholder values**. A placeholder is any
value containing `FILL` or `example.internal`. `sentinel setup-check` finds every one
of them and prints `file:line`, so after editing run:

```powershell
# On an installed VM (uses C:\sentinel\config\sentinel.env and C:\sentinel\inventory):
cd C:\sentinel\current\backend
..\venv\Scripts\python.exe -m sentinel.cli setup-check          # lists every FILL left, with file:line
..\venv\Scripts\python.exe -m sentinel.cli setup-check --fetch  # also reads each secret from CyberArk

# Or locally from the SENTINEL-Personal repo before building the bundle:
cd backend
$env:SENTINEL_CONFIG_FILE = "..\config\sentinel.env"
$env:SENTINEL_INVENTORY_DIR = "..\inventory"
$env:SENTINEL_SECRETS_FILE = "..\config\secrets.yaml"
.\.venv\Scripts\python.exe -m sentinel.cli setup-check
```

Order: section 1 and 2 before `install.ps1`, section 3 before ClickHouse, section 4 before
agent rollout, section 5 and 6 any time before go-live.

---

## 1. `config/sentinel.env` (copied to `C:\sentinel\config\sentinel.env` on each Windows VM)

`config/sentinel.env.example` has the same lines; `install.ps1` copies the `.example` on
first run. Lines below are for both files (the `.example` is 2 lines shorter: subtract 2).

| Line | Key | Placeholder | Put here |
| --- | --- | --- | --- |
| 13 | `SENTINEL_ENVIRONMENT` | `prod` | `prod` on prod VMs, `staging` on staging VMs |
| 19 | `SENTINEL_DEMO_ENV` | `false` | keep `false` in prod; `true` only on STG for validation (adds the DEMO button) |
| 24 | `SENTINEL_SITE` | `site1` | `site1` on VM 1, `site2` on VM 2 |
| 26 | `SENTINEL_PUBLIC_URL` | `https://FILL-sentinel-url` | URL users open (the Avi VIP FQDN) |
| 27–29 | `SENTINEL_TLS_CERTFILE`, `_KEYFILE`, `SENTINEL_CA_BUNDLE` | `C:\sentinel\certs\...` | keep paths; place the files there (see `infra/pre-req/05-certs-and-iis`) |
| 31 | `SENTINEL_FORWARDED_ALLOW_IPS` | `["FILL-avi-se-ip-1","FILL-avi-se-ip-2"]` | Avi Service Engine IPs |
| 35 | `SENTINEL_SECRETS_FILE` | `C:\sentinel\config\secrets.yaml` | keep: `install.ps1` copies the bundle's `secrets.yaml` there on the first install and never overwrites it (section 2) |
| 43 | `SENTINEL_INVENTORY_DIR` | `C:\sentinel\inventory` | your Git checkout of the inventory (section 5) |
| 45 | `SENTINEL_EXCEL_DASHBOARDS_DIR` | `C:\sentinel\excel-dashboards` | folder for `<app>.xlsx` workbooks (see [excel-dashboards.md](../guides/excel-dashboards.md)) |
| 48 | `SENTINEL_ARCHIVE_DIR` | `\\FILL-nas-host\sentinel` | UNC path of the NAS share for archive and backups |
| 57 | `SENTINEL_DATABASE_URL` | `...@FILL-postgres-host:5432/sentinel?sslmode=verify-full&sslrootcert=C:/sentinel/certs/corp-ca.pem` | PostgreSQL 16 host; **no password in the URL**; `sslrootcert` is the CA file of line 29, with `/` |
| 58 | `SENTINEL_DATABASE_PASSWORD_SECRET` | `postgres-password` | CyberArk name of the DB password (must be in `secrets.yaml`) |
| 65 | `SENTINEL_VICTORIA_NODES` | `["https://FILL-vm1:8428","https://FILL-vm2:8428"]` | both VictoriaMetrics nodes |
| 71 | `SENTINEL_CLICKHOUSE_NODES` | `["https://FILL-ch1:8443","https://FILL-ch2:8443"]` | both ClickHouse RHEL VMs |
| 75 | `SENTINEL_CLICKHOUSE_WRITE_PASSWORD_SECRET` | `clickhouse-write-password` | CyberArk secret name for gateway ClickHouse writer |
| 83 | `SENTINEL_INGEST_VIP` | `https://FILL-ingest-vip:4318` | Avi VIP agents send OTLP to |
| 84 | `SENTINEL_INGEST_FALLBACKS` | `["https://FILL-vm1:4318",...]` | each VM's gateway, used if the VIP is down |
| 85 | `SENTINEL_INGEST_TOKENS` | `["SENTINEL_INGEST_TOKEN"]` | CyberArk secret names for OTLP ingest tokens |
| 94 | `SENTINEL_CCP_URL` | `https://FILL-ccp-host` | CyberArk CCP base URL |
| 95–97 | `SENTINEL_CCP_CLIENT_CERT`, `_KEY`, `_CA_BUNDLE` | `C:\sentinel\certs\...` | keep paths; place the CCP client cert/key |
| 100 | `SENTINEL_CCP_DEFAULT_APP_ID` | `FILL-sentinel-app-id` | SENTINEL's CyberArk AppID |
| 101 | `SENTINEL_CCP_DEFAULT_SAFE` | `FILL-sentinel-safe` | SENTINEL's CyberArk Safe |
| 103 | `SENTINEL_AGENT_CCP_APP_ID` | `FILL-agent-app-id` | AppID the host agents use |
| 104 | `SENTINEL_AGENT_CCP_SAFE` | `FILL-agent-safe` | Safe holding the ingest token |
| 109 | `SENTINEL_LDAP_URL` | `ldaps://FILL-ad-host:636` | AD domain controller (LDAPS) |
| 110 | `SENTINEL_LDAP_BASE_DN` | `FILL-DC=corp,DC=local` | your base DN, e.g. `DC=bank,DC=local` |
| 111 | `SENTINEL_LDAP_UPN_SUFFIX` | `FILL-corp.local` | UPN suffix, e.g. `bank.local` |
| 113 | `SENTINEL_GROUP_ROLES` | `sentinel-viewers` ... | your AD group names for each role |
| 115–116 | `SENTINEL_ADMIN_USERS`, `SENTINEL_VIEWER_USERS` | `[]`, `[]` | keep `[]`: roles come from the AD groups of line 113. A name here gets that role whatever its groups; `setup-check` flags `dev` / `admin` |
| 126–128 | `SENTINEL_SSO_*` | `false` / empty | optional OIDC SSO (`SENTINEL_SSO_ENABLED`, `_ISSUER`, `_CLIENT_ID`) |
| 137 | `SENTINEL_SERVICENOW_URL` | `https://FILL-servicenow-instance` | ServiceNow instance URL (empty = ITSM off) |
| 140 | `SENTINEL_INTERNAL_ASSIGNMENT_GROUP` | `FILL-your-team-assignment-group` | your ServiceNow assignment group |
| 144, 151 | `SENTINEL_JIRA_URL`, `SENTINEL_GITHUB_API_URL` | empty | optional, for the Open issues view |
| 157 | `SENTINEL_DYNATRACE_URL` | empty | optional Dynatrace problem feed |
| 163 | `SENTINEL_AVI_URL` | `https://FILL-avi-controller` | Avi Controller URL |
| 166 | `SENTINEL_NAS_REST_URL` | `https://FILL-nas-filer` | NAS REST API URL (optional) |
| 169 | `SENTINEL_AI_BASE_URL` | empty | internal AI API (empty = AI off) |
| 173 | `SENTINEL_AI_ALLOWED_HOSTS` | `[]` | host part of the AI URL, e.g. `["ai.bank.local"]` |
| 176 | `SENTINEL_SMTP_HOST` | `FILL-smtp-relay` | SMTP relay |
| 177 | `SENTINEL_SMTP_FROM` | `sentinel@FILL-your-domain` | sender address |
| 178–179 | `SENTINEL_SMTP_USER_SECRET`, `_PASSWORD_SECRET` | `smtp-user`, `smtp-password` | CyberArk secret names for SMTP auth |
| 180–181 | `SENTINEL_MANAGER_EMAILS`, `SENTINEL_REPORT_RECIPIENTS` | `[]` | report recipients |
| 189 | `SENTINEL_ROTA_URL` | empty | on-call rota workbook URL (or upload it in the UI) |
| 196 | `SENTINEL_ONCALL_REGION` | `FILL-rota-region` | IANA zone matching the rota, e.g. `Asia/Kolkata` |
| 202 | `SENTINEL_NTP_SERVER` | `FILL-ntp-server` | site NTP server |
| 205–207 | `SENTINEL_SSH_USER_SECRET`, `_PASSWORD_SECRET`, `_KEY_PATH` | `ssh-user`, `ssh-password`, `C:\sentinel\certs\ssh_key` | SSH fix-action credentials & key path |
| 208–209 | `SENTINEL_WINRM_USER_SECRET`, `_PASSWORD_SECRET` | `winrm-user`, `winrm-password` | WinRM fix-action credentials |
| 210–212 | `SENTINEL_JENKINS_URL`, `_USER_SECRET`, `_TOKEN_SECRET` | `https://FILL-jenkins-url`, `jenkins-user`, `jenkins-token` | Jenkins fix-action controller URL & secrets |
| 215 | `SENTINEL_CHATOPS_ENABLED` | `false` | `true` to send Slack/Teams cards and accept their buttons (see `infra/pre-req/06-chatops/README.md`) |
| 216 | `SENTINEL_CHATOPS_PROVIDER` | `slack` | `slack` or `teams` |
| 217 | `SENTINEL_CHATOPS_WEBHOOK_URL_SECRET` | `chatops-webhook-url` | CyberArk name of the incoming-webhook URL (must be in `secrets.yaml`) |
| 218 | `SENTINEL_CHATOPS_SIGNING_SECRET` | `chatops-signing-secret` | CyberArk name of the Slack signing secret or Teams outgoing-webhook key |
| 219 | `SENTINEL_CHATOPS_CHANNEL_BY_APP` | `{}` | optional per-app webhook URLs, e.g. `{"jenkins":"https://…"}` |
| 221 | `SENTINEL_UI_MAX_PHASE` | `3` | `1`/`2`/`3` to roll out UI groups in phases |

## 2. `config/secrets.yaml` (CyberArk object names, no values)

| Lines | Placeholder | Put here |
| --- | --- | --- |
| every `app_id:` line (57 entries, lines 2–235) | `SENTINEL` | your SENTINEL CyberArk AppID (same as line 100 above) |
| every `safe:` line | `SENTINEL-PROD` | your Safe (`...-PROD` on prod, `...-STG` on staging) |
| every `object:` line | e.g. `avi-password` | the object name in the Safe, if yours differs |

Each `*_SECRET` key in `sentinel.env` and each `secret:` in an app YAML must have an entry
here. `setup-check` reports any that do not.

On the VMs this file is `C:\sentinel\config\secrets.yaml` (line 35): `install.ps1` copies it there on
the first install and never overwrites it. After an upgrade, `setup-check` names any new secret; add it there.

`config/redaction.yaml` (lines 1–35): add regexes for any bank-specific token or header
format before turning log ingestion on. No placeholders to fill.

## 3. ClickHouse: `infra/pre-req/03-clickhouse-rhel/clickhouse.env.example` → `/etc/sentinel/clickhouse.env`

| Line | Key | Put here |
| --- | --- | --- |
| 3 | `ROLE` | `replica` on ch1/ch2, `keeper` on the Keeper VM |
| 4 | `REPLICA_NAME` | `ch1` or `ch2` |
| 5–7 | `CH1_HOST`, `CH2_HOST`, `KEEPER_HOST` | FQDNs of the three RHEL VMs |
| 8–10 | `CCP_URL`, `CCP_APP_ID`, `CCP_SAFE` | same values as `sentinel.env` lines 94, 100, 101 |
| 16 | `NAS_MOUNT` | NAS mount point for ClickHouse backups |

## 4. Agents

| File | Line | Placeholder | Put here |
| --- | --- | --- | --- |
| `config/probe.json` (sample only; `sentinel agents render` writes one per host) | 2–4 | `FILL-host-fqdn`, `FILL-app-id`, `FILL-component-id` | host and its app/component from the inventory |
| same | 7, 9 | `/mnt/FILL-nas-export`, `/etc/FILL-app/` | NAS mounts to time, config folders to watch |
| same | 12, 14 | `https://FILL-sentinel-url/...` | `SENTINEL_PUBLIC_URL` |
| same | 16–19 | `FILL-ntp-server`, `FILL-ccp-host`, `FILL-agent-app-id`, `FILL-agent-safe` | same as `sentinel.env` lines 202, 94, 103, 104 |
| `infra/pre-req/02-agent-and-probe/ansible/inventory.example.ini` | 2–3 | `jnk-ctl-0x.example.internal` | the Linux hosts of each wave |
| `infra/pre-req/04-postgres-pg_stat_statements/setup_pg_stat_statements.sql` | 7 | `REPLACE_WITH_CYBERARK_SECRET` | the `sentinel_ro` password, typed at run time from CyberArk. Do not save it in the file. |

## 5. Inventory: edit `inventory/` (or copy from `fixtures/inventory-example/` to `SENTINEL_INVENTORY_DIR`)

App files `inventory/apps/<app>.yaml`. Same layout in every app file:

| App file | Prod URL line | Avi VS name line (`FILL-<app>-vs`) | NAS export line (`FILL:/vol/...`) | Staging URL line |
| --- | --- | --- | --- | --- |
| aquasec | 17 | 26 | – (k8s: set `expected_count`, line 54) | 47 |
| argocd | 17 | 26 | – (k8s, line 43) | 36 |
| argoworkflows | 17 | 26 | – (k8s, line 43) | 36 |
| artifactory | 17 | 34 | 54 | 27 |
| auto-remediation | 18 | 26 | – (k8s, line 43) | 36 |
| bitbucket | 17 | 34 | 43 | 52 |
| bitbucket-ext | 18 | 27 | 47 | 56 |
| code-review | 18 | 26 | – (k8s, line 43) | 36 |
| fortify | 17 | 26 | 45 | 54 |
| github | 17 | 26 | 35 | 44 |
| jenkins | 78 | (in `shared.yaml`) | (in `shared.yaml`) | 104 |
| mcp-server | 18 | 26 | – (k8s, line 43) | 36 |
| nexusiq | 17 | 26 | 46 | 55 |
| otkr | 18 | 26 | – (k8s, line 43) | 36 |
| performancecenter | 17 | 26 | 45 | 54 |
| sonarqube | 17 | 26 | 46 | 55 |
| teamcity | 17 | 26 | 46 | 55 |

Also in each app file: `owner_group`, `snow_ci` (CI name as shown in ServiceNow, or its `sys_id`) and `secret:` names
must be your real values.

Host files `inventory/hosts/<app>.ini`: replace every `*.example.internal` host
with your real server names, on these lines:

| Hosts file | Lines with `example.internal` |
| --- | --- |
| aquasec | 2, 12, 16 |
| argocd, argoworkflows, auto-remediation, code-review, mcp-server, otkr | 2 |
| artifactory | 2, 9–17, 21, 24, 27, 30, 33, 36, 39, 42, 46 |
| bitbucket | 2, 9–14, 18, 21, 24, 27, 30, 34 |
| bitbucket-ext, nexusiq | 2, 9–11, 15, 18, 22 |
| fortify, performancecenter | 2, 7–10, 16, 19, 22, 26 |
| github | 2, 9, 10, 13, 17 |
| jenkins | 10, 16–20, 33, 39, 42, 45, 48, 51 |
| sonarqube | 2, 9–12, 16, 19, 22, 26 |
| teamcity | 2, 7, 8, 11, 12, 16, 19, 22, 26 |

`inventory/shared.yaml`: line 75 (`ldap.corp.example.internal` → AD host),
line 87 (`metadata_url` → your ADFS/IdP metadata URL); every `snow_ci:` and
`owner_group:` in the file.

## 6. Code defaults you may want to change (`backend/sentinel/config.py`)

Change these in `sentinel.env` (prefix `SENTINEL_`), not in the code:

| config.py line | Setting | Default |
| --- | --- | --- |
| 15 | env file location | `C:\sentinel\config\sentinel.env` (override with `SENTINEL_CONFIG_FILE`) |
| 104 | `victoria_retention` | `90d` |
| 191 | `alert_on_placeholder_endpoints` | `false` (`true` only on test setups that answer on example hosts) |
| 216 | `series_budget` | `2000000` |
| 234, 237 | `retention_days`, `audit_retention_days` | `180`, `365` |
| 258 | `ui_max_phase` | `3` |

## 7. Before shipping to staging / production

1. **Database migrations:** run `alembic upgrade head` (through `0031_alert_noise`, which adds `alerts.noise`; `0029_view_usage` adds per-user view usage tracking).
2. **External Excel/CSV charts (optional):** define chart types (`line`, `bar`, `pie`, `donut`, `stat`, `table`) in `config/excel-charts.yaml` without modifying exported reports.
3. **Key defaults confirmed for go-live:** `SENTINEL_ADMIN_REQUIRES_SSO` stays `false` (SSO, LDAP, or password allowed for every role); `SENTINEL_AT_RISK_DAYS` defaults to `14`; `SENTINEL_AI_PRICE_PER_1K_TOKENS` is optional (when empty, `/api/apps/{app_id}/ai-usage` reports `"price not set"`).
4. **Rebuild the UI bundle:** run `infra/deploy/build-bundle.ps1` (which runs `npm run build` into `frontend/dist`) so `ui-dist` contains the latest frontend views and assets.
5. **Configure the static 502/503 fallback:** point your Avi VIP / IIS / Nginx `502`/`503` error page to `frontend/public/unavailable.html` (copied to `ui-dist/unavailable.html` on build).
6. **Clean up demo data after STG validation:** run `scripts/remove-demo.py` (dry-run), then `--apply` to disable `stg_demo`, hide the `DEMO` button, and back up/remove `fixtures/*demo*`.

<!-- claude-docs-sync-1220 -->
## Settings and steps added on 20 Dec

| Setting / step | What to fill | Where |
| --- | --- | --- |
| `SENTINEL_CYBERARK_PVWA_URL`, `SENTINEL_CYBERARK_EXPIRY_PROPERTY` | PVWA URL and the property that holds expiry (read-only user; never retrieves passwords) | `config/sentinel.env` |
| `SENTINEL_UI_TIME_ZONE` | e.g. `Asia/Kolkata` | `config/sentinel.env` |
| `SENTINEL_API_WORKERS`, `SENTINEL_API_RATE_LIMIT_ENABLED` | API processes (default 1); rate limits are per process | `config/sentinel.env` |
| `SENTINEL_SELF_SLO_TARGETS` | targets for Platform health; empty shows "target not set" | `config/sentinel.env` |
| `SENTINEL_LOGS_STORED_COLUMNS` | `true` only after `infra/pre-req/03-clickhouse-rhel/sql/apply-otel-logs-additions.sh` ran (go-live guide Step 2.7 item 8) | `config/sentinel.env` |
| `SENTINEL_MAP_HISTORY_LOOKBACK_DAYS`, `SENTINEL_UI_AGENTS_WARN_PCT`, `SENTINEL_UI_AGENTS_CRIT_PCT` | optional | `config/sentinel.env` |
| Per-app `credentials:`, licence dates, Jenkins OC URLs, Nexus IQ nodes (`avi_member`, `admin_port`) | real values; `FILL-` values stay disabled and are never polled | `inventory/apps/*.yaml` |
