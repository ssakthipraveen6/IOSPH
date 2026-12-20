# SENTINEL Inventory Guide (Schema v2)

## Adding an Application

1. Copy `inventory/apps/_TEMPLATE.yaml` to `inventory/apps/<app>.yaml`.
2. Fill in `app` (lowercase slug), `name`, `owner_group`, `snow_ci` (CI name as shown in ServiceNow, or its 32-hex `sys_id`), `category`, `tier`, and `regions`.
3. Add `components` (URLs, databases, Avi virtual services, NAS shares) and `shared` references to items in `inventory/shared.yaml`. Optional per-component `freshness_seconds:` overrides the global staleness window for that component.
4. Validate locally before committing:
   ```powershell
   sentinel inventory check ../inventory          # from backend\; the examples are in ../fixtures/inventory-example
   ```

## Adding a Node Group

Node groups represent large pools (e.g., 200 Windows build agents) without listing every host:

```yaml
node_groups:
  - id: win-build
    name: Windows Build Agents
    role: build_agent
    os: windows
    region: emea
    expected_count: 200
    discovery: pack
    warn_below_pct: 90
    crit_below_pct: 75
    owner_group: devops
```

## Server lists: one hosts file per app (Ansible style)

Keep each app's servers out of its YAML in `inventory/hosts/<app>.ini`, with the same name as `apps/<app>.yaml`. The format is an Ansible INI inventory:

```ini
[windows]
jnk-ctl-01
jnk-ctl-02

[linux]
jnk-agent-[001:200]
jnk-jump-0[1:2].example.internal

[controller]
jnk-ctl-0[1:2]

[build-agents]
jnk-agent-[001:200]
```

- `[windows]` and `[linux]` give each server's OS. SENTINEL uses it on the Hosts page and for `sentinel render-agent` / `sentinel agents render` when `--os` is not given. You can also write `os=windows` after a host name.
- Other groups are roles. Use them in the app YAML with `hosts_from`, on a component or a node group:
  ```yaml
  components:
    - id: controller
      kind: server
      hosts_from: controller          # or a list: [controller, extra-group]
  node_groups:
    - id: build-agents
      discovery: hosts
      hosts_from: build-agents        # os is filled from [windows]/[linux] when not set
  ```
- A server component or node group whose `id` matches a group name and lists no `hosts` gets that group without `hosts_from`.
- Hosts in the YAML and in the file are added together, without duplicates.
- Supported: ranges (`web[01:20]`, `db-[a:c]`), `[group:children]`, `key=value` after a host (such as `ansible_host=` and optional `sentinel_site=site2`), `#` and `;` comments. `[group:vars]` is accepted and ignored. Never put passwords here; secrets come from CyberArk.

## Site labels and Application log files

- **Site labels (`sentinel.site`):** Host agent configs default `sentinel.site` to `primary`. Override per host in `hosts/<app>.ini` (`sentinel_site=site2`), or via `site:` on an app, component, or `node_group`.
- **Application log files (`log_rules`):** Any `source` in `log_rules` starting with `/` (Linux) or a drive letter like `C:\` (Windows) configures a collector `filelog` receiver. Set `min_level` and optional `multiline_start` regex (defaults to timestamp-led lines so multi-line Java stack traces stay together):
  ```yaml
  log_rules:
    - source: /var/atlassian/application-data/bitbucket/log/atlassian-bitbucket.log
      min_level: WARN
      multiline_start: '^\d{4}-\d{2}-\d{2}'
  ```
- An error in the hosts file (unknown group, a host under both `[windows]` and `[linux]`, a bad line) rejects that app and keeps its last good version, the same as a YAML error. The line number is shown on the Inventory page.
- The file is optional: apps that list `hosts` in their YAML keep working. Start from `inventory/hosts/_TEMPLATE.ini`.
- Every example app already has one, with placeholder names (`*.example.internal`). `sentinel setup-check` lists each node group that still has placeholder servers, and node groups whose `expected_count` does not match the servers listed.
- `sentinel agents render --hosts <name> ...` works for any server in a hosts file, whether it belongs to a component or a node group.

## PROD and STG (the header toggle)

The PROD/STG toggle in the header filters every screen to one environment. Each item gets its environment like this:

1. Its own `env:` (`prod` or `staging`) on a component or node group.
2. Otherwise the app's `env:` at the top of the app file.
3. Otherwise the install default: `SENTINEL_INVENTORY_DEFAULT_ENV`, or `SENTINEL_ENVIRONMENT` when that is not set.

Shared items in `shared.yaml` can also use `env: all` (for example LDAP or SSO used by both).
Data SENTINEL cannot match to any inventory item (an unknown host or component) shows only in the default environment, so nothing is lost.
`SENTINEL_ENVIRONMENTS='["prod","staging"]'` sets which buttons the toggle offers. The Inventory files, Audit, Settings, Features and Dashboards pages are SENTINEL-wide and do not change with the toggle.

## Switching Off in Git vs Features Page

- **In Git (YAML):** Set `enabled: false` and `reason: "..."` on an app, component, node group, signal, or log pattern. A YAML `enabled: false` **cannot** be overridden by an admin in the UI.
- **In the Features page (Admin):** Admins can toggle or pause any view, collector, job, correlation rule, or inventory item without a Git commit. Every change is audited.

## Pausing for Maintenance

Set `paused_until: 2026-12-01T08:00:00Z` in YAML or use **Pause for...** (1 h, 4 h, 24 h, or custom date) in the Features page. Once the timestamp passes, monitoring resumes automatically.

## Dependency map (how correlation sees the estate)

SENTINEL builds a map from the files you already keep, so problems can be traced from an app down to the server, VIP or NAS behind it:

- An app **has** its components and node groups, and **uses** its `shared:` items.
- A `server` or `database` component, and every node group, **runs on** its hosts (from YAML or `hosts/<app>.ini`).
- An `avi_vs` component is **fronted by** the virtual service named in its `hosts`. SENTINEL reads the Avi pool members behind each one every minute and adds **routes to** links from the VIP to those servers. Pool members given as an IP are matched with `ansible_host=` in the hosts files.
- A `nas_share` component **exports** the path in its `hosts`. The same path in two apps is one export (a leading `FILL:` and a trailing `/` are ignored).
- Servers **mount** a NAS share when their probe lists `nas_paths`, or when the share names them:

```yaml
  - id: nas
    kind: nas_share
    hosts: ["/vol/bitbucket_shared"]
    mounted_by: [cluster-emea]   # component or node group ids of this app
```

NAS capacity comes from `SENTINEL_NAS_REST_URL` by default. A filer that answers SNMP (for example a Windows file server with the SNMP service) can be read over SNMP v2c instead, per share:

```yaml
  - id: nas
    kind: nas_share
    hosts: ["/vol/bitbucket_shared"]   # the export path, as above
    protocol: snmp
    filer_host: nas01.corp            # the filer SENTINEL asks (UDP 161, or port:)
    secret: nas01-snmp-community      # CyberArk: the read-only community
    volumes: ["D:"]                   # optional: only these drives / mount points; empty = every disk
```

SNMP gives used and total bytes (HOST-RESOURCES-MIB `hrStorageTable`); latency and IOPS need the REST API.

Anything two or more apps use (a server, a VIP or a NAS export) is treated as shared automatically. Add it to `shared.yaml` only when it needs its own owner or ServiceNow CI. Admins can see the map at `GET /api/inventory/map`.

Discovered links keep their source and when they were last seen. A link not seen for `link_max_age_days` (default 7) is left out of the map and listed as stale. Avi member discovery can be switched off on the Features page (collector `avi_members`). The Avi field names follow the Avi API reference (`/api/virtualservice-inventory` with `config.name`, `/api/pool-inventory/<uuid>` runtime counts, `/api/pool/<uuid>` `servers[].hostname` / `servers[].ip.addr`, `/api/sslkeyandcertificate/<uuid>` `certificate.not_after`); check them once on your controller with `sentinel capture-avi --out <dir>` (validation-test-plan.md, R3).

### Links SENTINEL discovers (Plan 14)

| Link | Source | Needs |
|---|---|---|
| server **connects to** server, VIP or IP | probe (`connections: true`, the default) every 5 min; ports in `ignore_ports` (SSH, RDP, WinRM, OTLP) are left out | probe → API 443 |
| Kubernetes namespace **mounts** NAS export | worker reads PersistentVolumes (NFS and `nfs.csi.k8s.io`) every 15 min | k8s component with `api_url`, `secret`, `cluster_name`, `namespaces` |
| NAS export **hosted on** shared filer | YAML: the `nas_share` component's `depends_on: [shared/<filer>]` | nothing |
| Avi VIP **has address** IP | Avi poller (VIP addresses, used to match probe connections) | Avi controller |
| app **calls** app | traces service graph every 15 min (phase 2) | `tracing.enabled` on both apps |

App-to-app traffic that is not in `depends_on_apps` shows on the Inventory page as **undeclared dependency**; an address that several servers of one app reach but that is in no hosts file shows as **unknown peer**.

Kubernetes component fields used by discovery and correlation:

```yaml
  - id: k8s
    kind: k8s_cluster
    cluster_name: build-emea        # as it appears in events and volume links
    namespaces: [ci-jenkins]         # this app's namespaces
    api_url: https://k8s-build.corp:6443
    secret: k8s-build-reader         # read-only token (get/list persistentvolumes, events)
```

## Correlation settings (`correlation.yaml`)

`correlation.yaml` sits next to `apps/`, `hosts/` and `shared.yaml` and is reloaded with them. It sets the grouping window, the look-back for ServiceNow and host file changes, which shared things group alerts (`group_on_common`), and the points each piece of evidence gives a root-cause candidate. The example file lists every setting with its default; a missing file means defaults. A file with errors is rejected, the last good values stay, and the error shows on the Inventory page.

A server, VIP, NAS export or shared item with no alert of its own is offered as a **silent suspect** when several alerting apps sit on it. Its score is `shared_suspect x alerting apps x (alerting apps / apps that use it)`, so a server used by exactly the two failing apps scores high and corporate LDAP used by every app scores low. Switch it off on the Features page (correlation rule `shared_suspect`).

Weights can be tuned from operators' verdicts: Settings > Correlation tuning shows, after 20 verdicts, how often each kind of evidence pointed at the real root and the YAML to paste. Once there are 20 verdicts, the confidence on new problems is the measured share of right roots for problems with the same number of reasons.

## Tracing (phase 2, off by default)

```yaml
tracing:
  enabled: true                    # off unless set
  service_name: jenkins-controller # OTEL_SERVICE_NAME; default: the app id
  services: []                     # other service names this app reports
  components: [controller-1]       # server components that run the Java agent; empty = all
  sample_pct: 10                   # share of normal traces kept; errors and slow ones always kept
  slow_ms: 1000
```

Then: `sentinel agents render-tracing --app <app> --out <dir>` writes one `<host>.env` per server with the Java agent settings (apply through a change and restart the app), and `sentinel agents render` again so the host agent forwards traces. The gateway adds a traces pipeline only when at least one app has tracing on and the collector switch `traces` is on. The Java agent jar is bundled once its SHA-256 is filled in `deploy/versions.json` (`otel_javaagent`).

## Open issues (Jira and GitHub)

The Open issues view (and the Issues tab on each app) lists each app's open Jira issues and GitHub issues (pull requests left out). Say where they live in the app's YAML:

```yaml
issues:
  jira:
    project: PLAT                # open issues of this project (statusCategory != Done)
    # or a JQL used as is; it must select open issues only:
    # jql: 'project = PLAT AND component = Jenkins AND statusCategory != Done ORDER BY priority DESC'
  github:
    repos: [platform/jenkins-shared-library, platform/jenkins-config]
    labels: [bug]                # optional: only issues with all of these labels
```

The server and token are global settings: `SENTINEL_JIRA_URL` (+ `SENTINEL_JIRA_API` server or cloud, `SENTINEL_JIRA_TOKEN_SECRET`) and `SENTINEL_GITHUB_API_URL` (+ `SENTINEL_GITHUB_TOKEN_SECRET`). The worker job `sync_issues` reads them every 15 minutes, read only. When a read fails, the view keeps the last good list and shows the error. Collector switches `jira` and `github` on the Features page turn a source off.

## Golden journeys (synthetic user checks)

A journey is a short list of steps SENTINEL runs like a user would, on a schedule. Health checks → Journeys shows the last run of each journey, which step failed and, for browser steps, a screenshot. A failed run writes `journey_up = 0`, so alert rules and SLOs (`signal: journey`) can use it. Add them to the app's YAML:

```yaml
journeys:
  - name: login-and-build        # a-z, 0-9, - and _
    every_s: 300                 # how often (60 to 86400 seconds)
    timeout_s: 120               # the whole journey
    component: web               # optional: the component it tests (its PROD/STG and switch apply)
    steps:
      - name: Sign-in page
        type: http
        url: https://jenkins.corp/login
        expect_status: 200
      - name: Start smoke build
        type: jenkins
        url: https://jenkins.corp
        job: sentinel-smoke            # a top-level job (for a folder: folder/job/name)
        secret: sentinel-journey-jenkins     # CyberArk value "user:api-token"
        wait_for_completion: true
        expect_result: SUCCESS
  - name: upload-download
    steps:
      - {name: Upload and read back 1 MB, type: upload_download,
         url: "https://artifactory.corp/artifactory/sentinel-probe/probe.bin",
         size_bytes: 1048576, secret: sentinel-journey-artifactory}
```

Step types and their keys:

| type | keys |
| --- | --- |
| `http` | `url`, `method` (GET), `expect_status` (200), `secret` |
| `jenkins` | `url`, `job`, `secret`, `wait_for_completion`, `expect_result`, `max_queue_wait_ms`, `poll_interval_seconds` |
| `git` | `repo` (clone URL; runs `git ls-remote`), `secret`, `git_bin` |
| `upload_download` | `url` (PUT, GET back, then DELETE), `size_bytes`, `secret` |
| `browser` | `url`, `actions`: list of `goto`, `click`, `fill_from_secret: {selector, secret}`, `expect_text` (needs Playwright and Chromium on the SENTINEL VM) |

Every step also takes `timeout_seconds`. A `secret` is a CyberArk name; a value `user:password` is sent as basic auth, any other value as a bearer token. Use a read-only or test account. The worker job `run_journeys` runs each journey when it is due; the collector switch `journeys` on the Features page stops all of them, and an app or component switch stops that one.

## Dynatrace problems (optional)

When `SENTINEL_DYNATRACE_URL` and the API token (scope `problems.read`) are set, the Alerts & on-call page lists Dynatrace's open problems under "From Dynatrace", read every 5 minutes. A problem belongs to an app when it is in one of the app's management zones:

```yaml
dynatrace:
  management_zones: ["DevOps - Jenkins"]
```

Nothing else depends on Dynatrace: SENTINEL keeps working the same when it is off or removed. The collector switch `dynatrace` turns it off.

## Server OS versions and targets

sentinel-probe sends each server's OS (name, release, build) with its package list. Versions & drift counts servers per OS (donut), and flags a server when:

- its OS differs from the one most servers of the same component or node group run (always on), or
- it differs from a `target_versions` entry with `category: os` (optional; `role` limits it to one role):

```yaml
target_versions:
  - {category: os, version: Windows Server 2022}
  - {category: os, role: database, version: RHEL 9}
```

OS names are shortened to `Windows Server 2016`, `RHEL 9` and so on; end of support comes from `versions/eol.yaml`.

## Inventory drift

The Inventory page lists where what SENTINEL sees differs from the files (`GET /api/inventory/drift`): Avi pool members that are in no hosts file or only under another app, VIPs with no pool members found, hosts sending agent data that are in no app, listed hosts that never reported or went silent, stale discovered links, and things shared by several apps. Fix the files in Git; the next reload clears the finding.

## DR and restore tests (`dr-tests.yaml`, optional)

The Leadership view shows the last DR switchover or restore test per app. Record each test in
`inventory/dr-tests.yaml` (next to `shared.yaml`). No file means the view says "Not recorded".
An app is OK when its latest test passed, met its RTO and RPO targets (when given) and is not
older than `max_age_days` (default 180). A bad file is reported on the view; nothing else breaks.

```yaml
max_age_days: 180
tests:
  - app: jenkins            # app id from apps/<app>.yaml
    date: 2026-08-14
    kind: dr                # dr | restore
    passed: true
    rto_target_min: 240     # optional, minutes
    rto_actual_min: 190
    rpo_target_min: 60
    rpo_actual_min: 40
    notes: "Switched to site B; 32 agents reconnected"
```

## Shared infra other teams own (Leadership > Shared infra)

Every item in `shared.yaml` is watched by default from our side, and the apps that use it come
from each app's `shared:` list and `depends_on: ["shared/<id>"]`. Keep `owner_group` and
`snow_ci` correct: `owner_group` is the team the draft incident goes to, and `snow_ci` is how
SENTINEL finds that team's ServiceNow incidents on the item. An incident on a shared item is
counted against it when one of these is true (each incident counted once):

1. SENTINEL's problem had the shared item as root cause and hit one of our apps.
2. A ServiceNow incident on the item's `snow_ci` opened while an app that uses the item had an alert or an incident (within 60 minutes).
3. One of our incidents is linked (parent/child) to an incident on the item's `snow_ci`.

Patch SLA used for CVEs on the same view: `SENTINEL_CVE_SLA_CRITICAL_DAYS` (default 15) and `SENTINEL_CVE_SLA_HIGH_DAYS` (default 30).

## Credentials and licences (expiry tracking)

Read-only. SENTINEL never logs or stores secret contents, and PVWA is only asked for
account properties (the password is never retrieved). Add a `credentials:` list to an app
YAML; the worker job `credential_expiry` checks each entry and writes
`sentinel_credential_days_left`, `sentinel_credential_expiry_unknown`,
`sentinel_credential_rotation_ok` (PVWA only) and `sentinel_credential_mismatch`.

| `expires_from` | Where the date comes from | Needs |
|---|---|---|
| `tls` | certificate served at `tls_endpoints` (`host:port`) | network path from the worker |
| `cyberark_file` | certificate object read through CCP (PEM in the secret field); certificates only | `safe`, `object`; the CCP AppID may read certificate objects only |
| `cyberark` | PVWA account property | `object`, `SENTINEL_CYBERARK_PVWA_URL`, read-only PVWA user, `SENTINEL_CYBERARK_EXPIRY_PROPERTY` (or per entry `expiry_property`) |
| `manual` | `expires_at` in the YAML | the date |

`paired_with: <certificate id>` makes a key take its certificate's date. `used_by` lists other
apps that break when it expires (they show on At risk). For `cyberark_file` with
`tls_endpoints`, SENTINEL also compares the served certificate with the one in the safe and
flags "served cert differs" (renewed but not deployed, or the other way round).

Where it shows: **Certificates & licences** (certificates list + Credentials table),
**Problems > Full-width map > At risk** and **Leadership** (items ending within 14 days).
`sentinel setup-check` names every entry that cannot give a date yet (unfilled object/safe,
manual without a date, unknown PVWA property, PVWA URL missing).

Licences: apps whose pack has no licence API (Jenkins/CloudBees, Nexus IQ, Fortify,
Performance Center) take the date from the YAML:

```yaml
endpoints:
  licence:
    product: CloudBees CI
    expires_at: 2027-03-31      # from the vendor contract
```

or from any JSON API with `path` + `expires_field` (see `inventory/apps/_TEMPLATE.yaml`).

## Fix actions: recovery check and rollback note

A fix action can say how to see that it worked and what to do if it did not:

```yaml
fix_actions:
  - id: restart-controller
    title: Restart Jenkins controller service
    type: winrm
    target: restart-jenkins.ps1
    verify:
      expr: 'max(jenkins_controller_up{sentinel_component="jenkins/controller-1"}) == 1'
      within_minutes: 10      # 1 to 240, default 10
    rollback: Start the previous service version from D:\jenkins\backup
```

After a run that ends "done", SENTINEL runs `expr` every minute. It counts as recovered when the query
returns at least one series and every value is non-zero (a `== 1` filter that matches, or a plain
up-metric at 1). Approvals then shows "Recovered after the fix", or after `within_minutes`
"Did not recover after the fix". If VictoriaMetrics could not be asked at all, it shows "Recovery
could not be checked", never "recovered". Both bad results are written to the audit log and
e-mailed to `SENTINEL_MANAGER_EMAILS`. Open alerts stay open on their own, so the problem stays
on Problems. `rollback` is shown on the approval card; SENTINEL does not run it.

## Jenkins OCs, Nexus IQ nodes and Bitbucket mirrors

**Jenkins with several Operations Centers.** Add one `kind: url` component per OC with
`role: operations_center` (one Jenkins token for all, as agreed). SENTINEL reads the controllers
each OC lists, then the agents of every online controller, so build agents need no fixed list:

```yaml
  - id: oc-1
    kind: url
    role: operations_center
    name: Jenkins OC 1
    owner_group: devops-platform
    hosts: ["FILL-https://jenkins-oc1.your-domain"]
    secret: jenkins-token
    labels: {oc: oc-1}
node_groups:
  - id: win-build
    role: build_agent
    os: windows
    parent: oc-1            # optional: only agents of this OC component
```

An agent counts in a group when it has no Jenkins labels, or has a label equal to the group `id`
or its `os` (`windows` / `linux`).

The tier (APS/DEV) comes from the controller name (`SENTINEL_JENKINS_TIER_PATTERNS`). To see which
controller an agent is configured for even when it is not connected, list the agent script under
`probe: jenkins_agent_files:` on the agents' node group in the app YAML (it goes into each agent
host's `probe.json`; FILL example paths are left out). The probe reads the controller URL and agent
name; it never reads the `-secret`. The Jenkins tab shows "Build agents by controller".

**Nexus IQ active/passive.** One `kind: url` component per node (not the VIP) and the Avi VIP as
`kind: avi_vs`. The `avi_member` label must be the server name as the Avi pool lists it (host name,
or IP if the pool uses IPs); without it the URL host is used. `admin_port` is the Dropwizard admin
port for `/healthcheck` (default 8071).

```yaml
  - id: node-1
    kind: url
    role: primary
    name: Nexus IQ node 1
    owner_group: secops
    hosts: ["FILL-https://nexusiq-node1.your-domain:8070"]
    admin_port: 8071
    labels: {avi_member: FILL-nexusiq-node1}
```

"Serving node down" is critical only for the node the Avi pool has enabled; the passive node
being down is a warning. Both nodes enabled in the pool is a warning.

Keep the users' URL (the VIP address) as a `kind: url` component with `role: vip`: it is still
checked as a URL, and it is polled as a Nexus IQ node only until a node URL of the same env is
filled in.

**Network paths (probe).** SENTINEL works out the paths each server group must reach from the app
YAML (its URL, database, NAS and Avi VIP, and the URLs of `depends_on_apps`). The probe on the first
3 servers (sorted by name) of each node group checks them with a TCP connect every run and writes
`probe_path_up` (1 open, 0 closed). Add, switch off or mark paths that must stay closed in
`<inventory>/connectivity.yaml`:

```yaml
paths:
  - id: build-to-artifactory          # new path
    from: jenkins/win-build           # app/node-group id
    to: FILL-artifactory.your-domain:443
  - id: "auto:jenkins/win-build->jenkins/db:5432"   # switch off a derived path
    disable: true
  - id: build-must-not-reach-prod-db  # must stay closed
    from: jenkins/win-build
    to: FILL-prod-db.your-domain:1521
    expect: blocked
```

Alerts: "Network path down" (critical, 3 min) and "Path that must stay closed is open" (critical,
2 min). A broken `connectivity.yaml` is ignored (derived paths still go out) and logged.

**Windows/Linux services (probe).** List services under `probe: services:` on a node group; the probe
writes `probe_service_up` and "Service down" warns after 3 min. FILL names are left out.

```yaml
node_groups:
  - id: win-build
    probe:
      services: ["jenkins-agent"]
```

**Not filled in yet.** A component whose address is still a `FILL-...` value is never polled or
checked and is shown as switched off with the reason "Not filled in yet", so a second node or
mirror you have not filled in does not turn the app red. `sentinel setup-check` lists it.

**Bitbucket mirrors.** Mirror state comes from each mirror's `/status`; lag is how long ago the
upstream last heard from the mirror (`mirrorServers`, admin token on the upstream).

<!-- claude-docs-sync-1220 -->
## Keys added on 20 Dec (short reference)

- `credentials:` item `expiry_ladder_days: [60, 20, 5]` overrides the default ladder (30 warn, 15/7/1 critical) for that item.
- Node group `probe: { services: [...] }`: services the probe checks (`sc query` / `systemctl is-active`). (`cert_paths:` for Linux PEM files is planned, not built yet.)
- `<inventory>/connectivity.yaml` `paths:`: add, disable or `expect: blocked` for derived network paths (paths are derived from the inventory automatically).
- Any value starting `FILL-` means "not filled in yet": the component shows disabled and is never polled.
