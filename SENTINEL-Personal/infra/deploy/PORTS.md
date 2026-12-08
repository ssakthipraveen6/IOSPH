# SENTINEL Network Ports

| Flow | Source | Destination | Port | Protocol | Purpose |
| --- | --- | --- | --- | --- | --- |
| `avi_vip→api` | Avi VIP | `sentinel-api` | 8443 | https | User & API traffic |
| `collectors→gateway` | Host/K8s collectors | `sentinel-gateway` | 4318 | http | OTLP ingest |
| `avi→gateway_syslog` | Avi SE | `sentinel-gateway` | 5514 | syslog | Avi request logs |
| `api_worker→postgres` | API & Worker | `localhost` | 5432 | postgres | State & audit DB |
| `api→ldap` | API | `localhost` | 636 | ldaps | AD authentication |
| `api_worker→victoria_1` | API & Worker | `localhost` | 8428 | http | Metrics query/write |
| `gateway→victoria_1` | Gateway | `localhost` | 8428 | http | Prometheus remote write |
| `api_worker→victoria_2` | API & Worker | `localhost` | 8429 | http | Metrics query/write |
| `gateway→victoria_2` | Gateway | `localhost` | 8429 | http | Prometheus remote write |
| `api_worker→clickhouse_1` | API & Worker | `localhost` | 8123 | http | Log query |
| `gateway→clickhouse_1` | Gateway | `localhost` | 8123 | http | Log insert |
| `clickhouse_1→keeper` | localhost | `clickhouse-keeper` | 9234 | tcp | Replication keeper |
| `api_worker→clickhouse_2` | API & Worker | `localhost` | 8124 | http | Log query |
| `gateway→clickhouse_2` | Gateway | `localhost` | 8124 | http | Log insert |
| `clickhouse_2→keeper` | localhost | `clickhouse-keeper` | 9234 | tcp | Replication keeper |
| `worker→aquasec_url` | Worker | `aquasec.example.internal` | 443 | https | Aqua Security health & poll |
| `worker→aquasec_url` | Worker | `aquasec-stg.example.internal` | 443 | https | Aqua Security health & poll |
| `worker→argocd_url` | Worker | `argocd.example.internal` | 443 | https | Argo CD health & poll |
| `worker→argocd_url` | Worker | `argocd-stg.example.internal` | 443 | https | Argo CD health & poll |
| `worker→argoworkflows_url` | Worker | `argoworkflows.example.internal` | 443 | https | Argo Workflows health & poll |
| `worker→argoworkflows_url` | Worker | `argoworkflows-stg.example.internal` | 443 | https | Argo Workflows health & poll |
| `worker→artifactory_url` | Worker | `artifactory.example.internal` | 443 | https | JFrog Artifactory & Xray health & poll |
| `worker→artifactory_url` | Worker | `artifactory-stg.example.internal` | 443 | https | JFrog Artifactory & Xray health & poll |
| `worker→auto-remediation_url` | Worker | `auto-remediation.example.internal` | 443 | https | Auto-Remediation Service health & poll |
| `worker→auto-remediation_url` | Worker | `auto-remediation-stg.example.internal` | 443 | https | Auto-Remediation Service health & poll |
| `worker→bitbucket_url` | Worker | `bitbucket.example.internal` | 443 | https | Bitbucket Data Center health & poll |
| `worker→bitbucket_url` | Worker | `bitbucket-stg.example.internal` | 443 | https | Bitbucket Data Center health & poll |
| `worker→bitbucket-ext_url` | Worker | `bitbucket-ext.example.internal` | 443 | https | Bitbucket External health & poll |
| `worker→bitbucket-ext_url` | Worker | `bitbucket-ext-stg.example.internal` | 443 | https | Bitbucket External health & poll |
| `worker→code-review_url` | Worker | `code-review.example.internal` | 443 | https | Code Review Service health & poll |
| `worker→code-review_url` | Worker | `code-review-stg.example.internal` | 443 | https | Code Review Service health & poll |
| `worker→fortify_url` | Worker | `fortify.example.internal` | 443 | https | Fortify SSC & ScanCentral health & poll |
| `worker→fortify_url` | Worker | `fortify-stg.example.internal` | 443 | https | Fortify SSC & ScanCentral health & poll |
| `worker→github_url` | Worker | `github.example.internal` | 443 | https | GitHub Enterprise Server health & poll |
| `worker→github_url` | Worker | `github-stg.example.internal` | 443 | https | GitHub Enterprise Server health & poll |
| `api→jnk-ctl-01_winrm` | API | `jnk-ctl-01` | 5986 | https | WinRM fix execution |
| `api→jnk-ctl-01_ssh` | API | `jnk-ctl-01` | 22 | tcp | SSH fix execution |
| `api→jnk-ctl-02_winrm` | API | `jnk-ctl-02` | 5986 | https | WinRM fix execution |
| `api→jnk-ctl-02_ssh` | API | `jnk-ctl-02` | 22 | tcp | SSH fix execution |
| `worker→jenkins_url` | Worker | `jenkins.example.internal` | 443 | https | CloudBees Jenkins health & poll |
| `api→jnk-stg-ctl-01_winrm` | API | `jnk-stg-ctl-01` | 5986 | https | WinRM fix execution |
| `api→jnk-stg-ctl-01_ssh` | API | `jnk-stg-ctl-01` | 22 | tcp | SSH fix execution |
| `worker→jenkins_url` | Worker | `jenkins-stg.example.internal` | 443 | https | CloudBees Jenkins health & poll |
| `worker→mcp-server_url` | Worker | `mcp-server.example.internal` | 443 | https | MCP Server health & poll |
| `worker→mcp-server_url` | Worker | `mcp-server-stg.example.internal` | 443 | https | MCP Server health & poll |
| `worker→nexusiq_url` | Worker | `nexusiq.example.internal` | 443 | https | Sonatype Nexus IQ health & poll |
| `worker→nexusiq_url` | Worker | `nexusiq-stg.example.internal` | 443 | https | Sonatype Nexus IQ health & poll |
| `worker→otkr_url` | Worker | `otkr.example.internal` | 443 | https | OTKR Service health & poll |
| `worker→otkr_url` | Worker | `otkr-stg.example.internal` | 443 | https | OTKR Service health & poll |
| `worker→performancecenter_url` | Worker | `performancecenter.example.internal` | 443 | https | Performance Center health & poll |
| `worker→performancecenter_url` | Worker | `performancecenter-stg.example.internal` | 443 | https | Performance Center health & poll |
| `worker→sonarqube_url` | Worker | `sonarqube.example.internal` | 443 | https | SonarQube Enterprise health & poll |
| `worker→sonarqube_url` | Worker | `sonarqube-stg.example.internal` | 443 | https | SonarQube Enterprise health & poll |
| `worker→teamcity_url` | Worker | `teamcity.example.internal` | 443 | https | JetBrains TeamCity health & poll |
| `worker→teamcity_url` | Worker | `teamcity-stg.example.internal` | 443 | https | JetBrains TeamCity health & poll |
