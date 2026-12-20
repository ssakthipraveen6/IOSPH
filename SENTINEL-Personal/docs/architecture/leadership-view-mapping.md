# DevOps leadership and shared-infra view: coverage mapping (proposal, no code changed)

Date: 2026-12-17 (v2). Status: **built 2026-12-17** (Report > Leadership; Summary and Shared infra tabs). The Coverage map and Detail-by-area tabs of the sample stay here as planning notes; items marked New below are not built unless listed under "Built".

**v2 scope (Praveen, 2026-12-17):** SENTINEL is purely for the DevOps team and the DevOps tools we run. Regulator rules (RBI, SEBI, PCI and so on), audit findings, payments/settlement, SOC alerts and business cost are removed. The shared-infra tab now shows incident count, minutes lost, P1 count and an incident log (our INC + owner team INC) per shared item, for 30 days / 90 days / 12 months.
 Sample page: `leadership-view-sample.html` (same folder).
Proposed menu entry: **Report > Leadership** (viewer and up). Menu would go from 32 to 33 entries.

Legend: **Have** = SENTINEL already collects it. **Partial** = data exists, small change needed. **New** = new collector, new table or manual feed. **Out** = not a DevOps-platform concern; leave off or manual feed only.

Note: the "critical services" are the developer journeys 3,000 teams depend on (code push, build, scan, artifact pull, deploy, login), not payments or trades.

## 1. Business service health
| Item | Status | Source today / what is needed |
|---|---|---|
| Availability vs SLA / impact tolerance | Have | `sentinel/slo.py` (burn), `api/slos.py`, `health/rollup.py`; tolerance = `slo_objective` in app YAML |
| Transaction success rate | Partial | Pack pollers (Jenkins build results, Artifactory request errors). Need "platform-caused failure" split |
| End-to-end journey latency | Have | `journeys/` (http, git, jenkins, upload_download, browser steps) |
| Incidents on our tools, teams affected | Partial | Correlation + `itsm/servicenow.py`; "teams affected" count is new |
| Builds failed by the platform (not code) | Partial | Jenkins / TeamCity packs; failure-reason split is new |

## 2. Operational resilience and DR
| Item | Status | Source / need |
|---|---|---|
| RTO / RPO achieved in drills | New | DR drill register (YAML or table): date, RTO/RPO target vs got |
| Last DR switchover per system | New | Same register |
| Backup success, last tested restore | Partial | `backup_ok` metric in `api/scorecard.py`; `backup.py` (SENTINEL itself). Restore-test date is new |
| Single points of failure / concentration | Have | `correlate/risks.py` `single_point_risks`, `/api/risks` |
| Replication lag to DR | Have | `api/databases.py` (db_replication_lag_seconds), `api/infra.py` geo (Bitbucket mirror, Artifactory) |

## 3. Stability (SRE)
| Item | Status | Source / need |
|---|---|---|
| Golden signals per app | Have | Golden signals readiness, metrics store, pack pollers |
| SLO attainment and error budget burn | Have | `slo.py` (fast/slow burn) |
| P1/P2 count, MTTD, MTTA, MTTR | Partial | MTTR in `api/management.py`; P1/P2 from ServiceNow priority; MTTD and MTTA new (alert ack exists, migration 0019) |
| Repeat incidents, problems without root cause | Partial / New | Similar-incidents exists; ServiceNow problem records new |
| Capacity headroom and peak readiness | Have / Partial | `api/capacity.py` runway; peak calendar new |
| Infra basics (CPU, mem, disk, DB, LB, network) | Have | Agents, DB receivers, Avi and NAS pollers. MQ/Kafka not in scope today |

## 4. Change and release risk
| Item | Status | Source / need |
|---|---|---|
| Change success rate, changes that caused incidents | Partial | `api/changes.py` (risky flag, `/impact`); need CR-to-incident link rate |
| Emergency / unauthorised changes | New | Read CR `type` from ServiceNow; flag deploys seen (Jenkins/Argo CD) with no approved CR |
| Changes in freeze windows | New | Freeze calendar next to `maintenance.py` windows |
| Deploy frequency, rollback rate | Partial | Argo CD and Jenkins packs |

## 5. Security and DevSecOps
| Item | Status | Source / need |
|---|---|---|
| Critical/high CVEs by age vs patch SLA | Partial | `security/scan.py` + `api/security.py`; add SLA days config and age bucket |
| Patch compliance, EOL OS/DB/runtime | Have | `security/eol.py` |
| Certificate, key and licence expiry | Have | `api/licences.py` |
| Privileged access, break-glass | Partial | Emergency override in approvals; PAM (CyberArk) sessions are new / owned by PAM team |
| Pipeline security (SAST/SCA gates, secrets) | Have | Fortify, SonarQube, Nexus IQ, Aqua packs |
| Config drift vs CIS | Partial / New | Versions and drift exists; CIS baseline check new |

## 6. Access and approvals
| Item | Status | Source / need |
|---|---|---|
| Two-person approval (operator then a different manager) | Have | approvals |
| Emergency override use | Have | approvals (notifies management) |
| Admin actions logged | Have | `audit.py`, Access & audit view |

## 7. Third party and vendor
| Item | Status | Source / need |
|---|---|---|
| Vendor SLA performance | New | Vendor status pages / ServiceNow vendor tickets |
| Third-party incidents hitting us | New | Tag in correlation (vendor as a shared item) |
| Contract, support, licence end dates | Partial | Licences view; support end date field new |

## 8. Team load
| Item | Status | Source / need |
|---|---|---|
| Tool licence seats used vs bought | Partial | Pack pollers report seats for some tools |
| Toil vs automation | Partial | Action runs (`actions/runner.py`) x minutes saved |
| On-call load, after-hours pages | Partial | `oncall/rota.py` + alert history |
| Risk register with owner and due date | Partial | `/api/risks` finds risks; owner/due/status table new |

## 9. Shared infra owned by other teams (Praveen: monitored by default)
Agreed direction (2026-12-17): infra our tools depend on but other teams own **is monitored by default**.

Access levels: **L0** outside-in only (synthetic login, LDAP bind, DNS resolve, TCP connect, mount check, test secret fetch; no access needed). **L1** read-only API or read-only user. **L2** read-only agent on their host, with their OK. **L3** full (our own tools).

| Shared item | Owner | Default level | Today in code |
|---|---|---|---|
| SSO | IAM | L0 | `shared.yaml` `corp-sso` + `sso_shared` correlation rule; synthetic login via journeys |
| LDAP | IAM | L0 | `shared.yaml` `corp-ldap`; LDAP bind check is new |
| NAS | Storage | L1 | `collect/pollers/nas.py`, `shared.yaml` nas-* |
| Avi | Network | L1 | `collect/pollers/avi.py`, `shared.yaml` avi-* |
| Shared PostgreSQL | DBA | L1 | DB receivers, `shared.yaml` `pg-core` |
| Build K8s clusters | Platform | L1 | `connectors/k8s.py`, `pollers/k8s_volumes.py` |
| Servers | Server team | L2 | Agent (`collect/agent_config.py`) |
| DNS, firewall path, CyberArk, SMTP, ServiceNow | various | L0 | New: small built-in L0 checks |

Incident counts per shared item (new, v2):
- Count (Praveen 2026-12-18): **any incident on a shared component that caused an issue to a DevOps tool**. Three sources, each incident counted once:
  1. SENTINEL correlation marked the shared item as root and a tool was affected.
  2. A ServiceNow INC on the shared item's `snow_ci` (e.g. CI-NAS-EMEA, any assignment group) whose open time overlaps an alert, SLO burn or INC on a tool that uses that item.
  3. Our tool INC is linked (parent/child or related) to an INC on the shared item.
  Each row shows "Found by" so the team can see why it was counted.
- Shown per item: incidents, P1 count, minutes lost, our tools hit; period 30 d / 90 d / 12 months; click a row to filter the incident log (date, our INC, owner INC, item, priority, duration, tools hit, what happened, status).
- Needs: a stored link from incident to shared-item root (a small table or a column on the incident row), and a query/API such as `GET /api/shared-infra?days=90`.

Behaviour in the view:
1. Every shared item an app uses (`shared.yaml` + app `shared:` list) gets L0 checks automatically.
2. When a shared item fails, it is the root, our apps are "affected", one alert not many.
3. Draft incident goes to the owner team's ServiceNow group (`owner_group`), linked to our internal one (existing two-incident flow).
4. Minutes lost to shared infra are counted separately in SLO and management reports.
5. Turning a shared item off needs admin + reason; it stays listed as "not watched".
6. Monthly dependency report per owner team.

## Open questions for Praveen
1. Menu place: **Report > Leadership** as a new entry, or a tab inside Management summary?
2. Who may see it: viewer and up, or manager and up?
3. Is there a DR / restore test record today (sheet, ServiceNow, Confluence) we can read, or do we start a YAML register?
4. Which other teams will give read-only (L1) access, and who to ask?

## Built (2026-12-17)
- Backend: `sentinel/sharedinfra.py` (attribution, 3 sources, merge within 60 min), `sentinel/api/shared_infra.py` (`GET /api/shared-infra?days=1..366`, default 90), `sentinel/api/leadership.py` (`GET /api/leadership?days=7..90`, default 30), `sentinel/drtests.py` (optional `inventory/dr-tests.yaml`), ServiceNow incidents now read `priority`, `resolved_at`, `parent_incident`, `assignment_group`; settings `cve_sla_critical_days` (15) and `cve_sla_high_days` (30). Management summary now builds its ServiceNow client from settings (before, `app.state.servicenow` was never set, so tickets never showed there).
- Frontend: `views/leadership/` (LeadershipView with Summary and Shared infra tabs), menu Report > Leadership (33 entries), view switch `leadership` closes both APIs.
- Not built yet (need new collectors or data): L0 checks for DNS, firewall path, CyberArk, SMTP and ServiceNow reachability as shared kinds; MTTD; emergency / no-CR change detection; vendor SaaS incidents; licence seat use; CIS baseline.
