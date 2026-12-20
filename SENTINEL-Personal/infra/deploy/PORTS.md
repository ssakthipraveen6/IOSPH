# SENTINEL Network Ports

| Flow | Source | Destination | Port | Protocol | Purpose |
| --- | --- | --- | --- | --- | --- |
| `avi_vip→api` | Avi VIP | `sentinel-api` | 8443 | https | User & API traffic |
| `collectors→gateway` | Host/K8s collectors | `sentinel-gateway` | 4318 | http | OTLP ingest |
| `probes→sentinel_url` | Host probes | `localhost` | 8443 | https | Package list (SBOM) and connections upload |
| `avi→gateway_syslog` | Avi SE | `sentinel-gateway` | 5514 | syslog | Avi request logs |
| `api_worker→postgres` | API & Worker | `localhost` | 5432 | postgres | State & audit DB |
| `api→ldap` | API | `localhost` | 636 | ldaps | AD authentication |
| `api_worker→victoria_1` | API & Worker | `localhost` | 8428 | http | Metrics query/write |
| `gateway→victoria_1` | Gateway | `localhost` | 8428 | http | Prometheus remote write |
| `api_worker→victoria_2` | API & Worker | `localhost` | 8429 | http | Metrics query/write |
| `gateway→victoria_2` | Gateway | `localhost` | 8429 | http | Prometheus remote write |
| `api_worker→clickhouse_1` | API & Worker | `localhost` | 8123 | http | Log query |
| `gateway→clickhouse_1` | Gateway | `localhost` | 8123 | http | Log insert |
| `clickhouse_1→keeper` | localhost | `clickhouse-keeper` | 9281 | tcp | Replication keeper (TLS) |
| `api_worker→clickhouse_2` | API & Worker | `localhost` | 8124 | http | Log query |
| `gateway→clickhouse_2` | Gateway | `localhost` | 8124 | http | Log insert |
| `clickhouse_2→keeper` | localhost | `clickhouse-keeper` | 9281 | tcp | Replication keeper (TLS) |
| `worker→aquasec_url` | Worker | `aquasec.example.internal` | 443 | https | Aqua Security health & poll |
| `gateway→aquasec_db` | Gateway | `aqua-db-01.example.internal` | 5432 | postgres | Aqua Security database metrics (postgresql) |
| `worker→aquasec_db` | Worker | `aqua-db-01.example.internal` | 5432 | postgres | Aqua Security query statistics (pg_stat_statements) |
| `worker→aquasec_url` | Worker | `aquasec-stg.example.internal` | 443 | https | Aqua Security health & poll |
| `worker→argocd_url` | Worker | `argocd.example.internal` | 443 | https | Argo CD health & poll |
| `worker→argocd_url` | Worker | `argocd-stg.example.internal` | 443 | https | Argo CD health & poll |
| `worker→argoworkflows_url` | Worker | `argoworkflows.example.internal` | 443 | https | Argo Workflows health & poll |
| `worker→argoworkflows_url` | Worker | `argoworkflows-stg.example.internal` | 443 | https | Argo Workflows health & poll |
| `worker→artifactory_url` | Worker | `artifactory.example.internal` | 443 | https | JFrog Artifactory & Xray health & poll |
| `worker→artifactory_url` | Worker | `artifactory-stg.example.internal` | 443 | https | JFrog Artifactory & Xray health & poll |
| `gateway→artifactory_db` | Gateway | `art-db-01.example.internal` | 5432 | postgres | JFrog Artifactory & Xray database metrics (postgresql) |
| `worker→artifactory_db` | Worker | `art-db-01.example.internal` | 5432 | postgres | JFrog Artifactory & Xray query statistics (pg_stat_statements) |
| `worker→artifactory_url` | Worker | `artifactory-apac.your-domain` | 443 | https | JFrog Artifactory & Xray health & poll |
| `worker→artifactory_url` | Worker | `artifactory-amer.your-domain` | 443 | https | JFrog Artifactory & Xray health & poll |
| `worker→artifactory_url` | Worker | `xray-emea.your-domain` | 443 | https | JFrog Artifactory & Xray health & poll |
| `worker→artifactory_url` | Worker | `xray-apac.your-domain` | 443 | https | JFrog Artifactory & Xray health & poll |
| `worker→artifactory_url` | Worker | `xray-amer.your-domain` | 443 | https | JFrog Artifactory & Xray health & poll |
| `worker→auto-remediation_url` | Worker | `auto-remediation.example.internal` | 443 | https | Auto-Remediation Service health & poll |
| `worker→auto-remediation_url` | Worker | `auto-remediation-stg.example.internal` | 443 | https | Auto-Remediation Service health & poll |
| `worker→bitbucket_url` | Worker | `bitbucket.example.internal` | 443 | https | Bitbucket Data Center health & poll |
| `gateway→bitbucket_db` | Gateway | `bb-db-01.example.internal` | 5432 | postgres | Bitbucket Data Center database metrics (postgresql) |
| `worker→bitbucket_db` | Worker | `bb-db-01.example.internal` | 5432 | postgres | Bitbucket Data Center query statistics (pg_stat_statements) |
| `worker→bitbucket_url` | Worker | `bitbucket-stg.example.internal` | 443 | https | Bitbucket Data Center health & poll |
| `worker→bitbucket_url` | Worker | `bitbucket-mirror-apac.your-domain` | 443 | https | Bitbucket Data Center health & poll |
| `worker→bitbucket_url` | Worker | `bitbucket-mirror-amer.your-domain` | 443 | https | Bitbucket Data Center health & poll |
| `worker→bitbucket-ext_url` | Worker | `bitbucket-ext.example.internal` | 443 | https | Bitbucket External health & poll |
| `gateway→bitbucket-ext_db` | Gateway | `bbx-db-01.example.internal` | 5432 | postgres | Bitbucket External database metrics (postgresql) |
| `worker→bitbucket-ext_db` | Worker | `bbx-db-01.example.internal` | 5432 | postgres | Bitbucket External query statistics (pg_stat_statements) |
| `worker→bitbucket-ext_url` | Worker | `bitbucket-ext-stg.example.internal` | 443 | https | Bitbucket External health & poll |
| `worker→code-review_url` | Worker | `code-review.example.internal` | 443 | https | Code Review Service health & poll |
| `worker→code-review_url` | Worker | `code-review-stg.example.internal` | 443 | https | Code Review Service health & poll |
| `worker→fortify_url` | Worker | `fortify.example.internal` | 443 | https | Fortify SSC & ScanCentral health & poll |
| `gateway→fortify_db` | Gateway | `fty-db-01.example.internal` | 1433 | tcp | Fortify SSC & ScanCentral database metrics (sqlserver) |
| `worker→fortify_url` | Worker | `fortify-stg.example.internal` | 443 | https | Fortify SSC & ScanCentral health & poll |
| `worker→github_url` | Worker | `github.example.internal` | 443 | https | GitHub Enterprise Server health & poll |
| `worker→github_url` | Worker | `github-stg.example.internal` | 443 | https | GitHub Enterprise Server health & poll |
| `api→jnk-ctl-01_winrm` | API | `jnk-ctl-01` | 5986 | https | WinRM fix execution |
| `api→jnk-ctl-01_ssh` | API | `jnk-ctl-01` | 22 | tcp | SSH fix execution |
| `api→jnk-ctl-02_winrm` | API | `jnk-ctl-02` | 5986 | https | WinRM fix execution |
| `api→jnk-ctl-02_ssh` | API | `jnk-ctl-02` | 22 | tcp | SSH fix execution |
| `gateway→jenkins_db` | Gateway | `jnk-db-01.example.internal` | 5432 | postgres | CloudBees Jenkins database metrics (postgresql) |
| `worker→jenkins_db` | Worker | `jnk-db-01.example.internal` | 5432 | postgres | CloudBees Jenkins query statistics (pg_stat_statements) |
| `worker→jenkins_url` | Worker | `jenkins.example.internal` | 443 | https | CloudBees Jenkins health & poll |
| `api→jnk-stg-ctl-01_winrm` | API | `jnk-stg-ctl-01` | 5986 | https | WinRM fix execution |
| `api→jnk-stg-ctl-01_ssh` | API | `jnk-stg-ctl-01` | 22 | tcp | SSH fix execution |
| `worker→jenkins_url` | Worker | `jenkins-stg.example.internal` | 443 | https | CloudBees Jenkins health & poll |
| `worker→jenkins_url` | Worker | `jenkins-oc-01.your-domain` | 443 | https | CloudBees Jenkins health & poll |
| `worker→jenkins_url` | Worker | `jenkins-oc-02.your-domain` | 443 | https | CloudBees Jenkins health & poll |
| `worker→jenkins_url` | Worker | `jenkins-oc-03.your-domain` | 443 | https | CloudBees Jenkins health & poll |
| `worker→jenkins_url` | Worker | `jenkins-oc-04.your-domain` | 443 | https | CloudBees Jenkins health & poll |
| `worker→jenkins_url` | Worker | `jenkins-oc-05.your-domain` | 443 | https | CloudBees Jenkins health & poll |
| `worker→mcp-server_url` | Worker | `mcp-server.example.internal` | 443 | https | MCP Server health & poll |
| `worker→mcp-server_url` | Worker | `mcp-server-stg.example.internal` | 443 | https | MCP Server health & poll |
| `worker→nexusiq_url` | Worker | `nexusiq.example.internal` | 443 | https | Sonatype Nexus IQ health & poll |
| `gateway→nexusiq_db` | Gateway | `iq-db-01.example.internal` | 5432 | postgres | Sonatype Nexus IQ database metrics (postgresql) |
| `worker→nexusiq_db` | Worker | `iq-db-01.example.internal` | 5432 | postgres | Sonatype Nexus IQ query statistics (pg_stat_statements) |
| `worker→nexusiq_url` | Worker | `nexusiq-stg.example.internal` | 443 | https | Sonatype Nexus IQ health & poll |
| `worker→nexusiq_url` | Worker | `nexusiq-node1.your-domain` | 8070 | https | Sonatype Nexus IQ health & poll |
| `worker→nexusiq_node-primary-url_admin` | Worker | `nexusiq-node1.your-domain` | 8071 | https | Sonatype Nexus IQ admin port /healthcheck |
| `worker→nexusiq_url` | Worker | `nexusiq-node2.your-domain` | 8070 | https | Sonatype Nexus IQ health & poll |
| `worker→nexusiq_node-secondary-url_admin` | Worker | `nexusiq-node2.your-domain` | 8071 | https | Sonatype Nexus IQ admin port /healthcheck |
| `worker→otkr_url` | Worker | `otkr.example.internal` | 443 | https | OTKR Service health & poll |
| `worker→otkr_url` | Worker | `otkr-stg.example.internal` | 443 | https | OTKR Service health & poll |
| `worker→performancecenter_url` | Worker | `performancecenter.example.internal` | 443 | https | Performance Center health & poll |
| `gateway→performancecenter_db` | Gateway | `pc-db-01.example.internal` | 1433 | tcp | Performance Center database metrics (sqlserver) |
| `worker→performancecenter_url` | Worker | `performancecenter-stg.example.internal` | 443 | https | Performance Center health & poll |
| `worker→sonarqube_url` | Worker | `sonarqube.example.internal` | 443 | https | SonarQube Enterprise health & poll |
| `gateway→sonarqube_db` | Gateway | `sonar-db-01.example.internal` | 5432 | postgres | SonarQube Enterprise database metrics (postgresql) |
| `worker→sonarqube_db` | Worker | `sonar-db-01.example.internal` | 5432 | postgres | SonarQube Enterprise query statistics (pg_stat_statements) |
| `worker→sonarqube_url` | Worker | `sonarqube-stg.example.internal` | 443 | https | SonarQube Enterprise health & poll |
| `worker→teamcity_url` | Worker | `teamcity.example.internal` | 443 | https | JetBrains TeamCity health & poll |
| `gateway→teamcity_db` | Gateway | `tc-db-01.example.internal` | 5432 | postgres | JetBrains TeamCity database metrics (postgresql) |
| `worker→teamcity_db` | Worker | `tc-db-01.example.internal` | 5432 | postgres | JetBrains TeamCity query statistics (pg_stat_statements) |
| `worker→teamcity_url` | Worker | `teamcity-stg.example.internal` | 443 | https | JetBrains TeamCity health & poll |
| `worker→corp-ldap_ldap` | Worker | `ldap.corp.example.internal` | 636 | ldaps | Corporate Active Directory / LDAP: LDAP bind check |
| `worker→corp-sso_sso` | Worker | `sso.corp.example.internal` | 443 | https | Corporate SSO: federation metadata check |

<!-- claude-docs-sync-1220 -->
## Outbound connections added on 20 Dec

| From | To | Port | Why |
| --- | --- | --- | --- |
| SENTINEL VM (worker) | CyberArk PVWA | 443 | Read-only account list and expiry property (never password retrieval) |
| SENTINEL VM (worker) | CyberArk CCP | 443 (mTLS) | Fetch `.crt` objects for certificate expiry |
| SENTINEL VM (worker) | S3 endpoint (Artifactory storage) | 443 | Direct S3 check (SigV4, read-only) |
| SENTINEL VM | Ingest gateway self metrics | 8888 (local) | Gateway health on Platform page |
| SENTINEL VM (API, worker) | ClickHouse | 8123 (HTTP) | Log queries, archive, schema check for the log additions |
| Probe hosts | Derived path targets | per path | Network path checks (`probe_path_up`) |
