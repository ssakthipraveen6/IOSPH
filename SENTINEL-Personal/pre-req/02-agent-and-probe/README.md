# SENTINEL agent rollout (offline, in waves, with rollback)

Each host runs two services:

| Service | What it runs |
| --- | --- |
| `sentinel-otelcol` | `sentinel-probe launch-collector`, which reads the ingest token from CyberArk CCP with the host's client certificate and starts `otelcol-contrib` with the token in its environment only |
| `sentinel-probe` | the host probe (localhost URL, NAS latency, NTP, handles, TCP, watched files, packages) |

Nothing secret is written to disk. Each host needs a CyberArk client certificate
(`/etc/sentinel-agent/ccp-client.pem` and `.key`, or
`C:\ProgramData\SENTINEL\agent\ccp-client.pem` and `.key`) that CCP allows to read
the ingest-token object set in `agent_ccp_*` in the SENTINEL config.

## 1. Build the bundle (build machine)

`deploy\build-bundle.ps1` writes `agent-linux\` (otelcol RPM, `sentinel-probe.pyz`) and
`agent-windows\` (otelcol exe, `sentinel-probe.exe`, WinSW). Every download is checked
against `deploy/versions.json`.

## 2. Plan the waves and render the configs (SENTINEL server)

```powershell
sentinel agents waves --app jenkins --size 10%
sentinel agents render --os linux   --out D:\rendered --hosts jnk-ctl-01 jnk-ctl-02
sentinel agents render --os windows --out D:\rendered --hosts jnk-win-01
```

Canary hosts (`probe.canary: true`) are wave 1. No node group loses more than 20% at once.

## 3. Linux (Ansible, offline)

Set the role defaults in `group_vars` (bundle and rendered folders, `sentinel_url`,
`ccp_*` for the rollout machine). Then, one wave at a time:

```bash
ansible-playbook -i waves/wave1.ini pre-req/02-agent-and-probe/ansible/site.yml
ansible-playbook -i waves/wave1.ini pre-req/02-agent-and-probe/ansible/rollback.yml   # put the previous version back
```

For each host the role keeps the running version in `/opt/sentinel-agent/prev`, installs
the new one, and waits until `GET /api/ingest/fleet-state/<host>` says `reporting`.
If a host fails, that host is rolled back and the play stops (`max_fail_percentage: 0`).

## 4. Windows (PowerShell over WinRM, or from SCCM)

```powershell
.\pre-req\02-agent-and-probe\windows\Invoke-Wave.ps1 -Hosts jnk-win-01,jnk-win-02 `
  -BundleDir D:\bundle\agent-windows -RenderedRoot D:\rendered `
  -SentinelUrl https://sentinel.example.internal -CcpUrl https://ccp.example.internal `
  -CcpAppId SENTINEL -CcpSafe SF-SENTINEL -CcpCertThumbprint <thumbprint>
# Roll a wave back:
.\pre-req\02-agent-and-probe\windows\Invoke-Wave.ps1 -Hosts jnk-win-01,jnk-win-02 -Rollback ...
```

SCCM can run `Install-SentinelAgent.ps1 -BundleDir <dir> -RenderedDir <dir>` on each host
directly; `-Rollback $true` restores `C:\ProgramData\SENTINEL\agent\prev`.

## 5. Kubernetes agents

Each `k8s_cluster` component gets two collectors: a daemonset (node and pod metrics, container logs) and one
cluster collector (cluster metrics and events). Both use the upstream OpenTelemetry Collector Helm chart.

1. Render the values on the SENTINEL server:

   ```bash
   sentinel agents render-k8s --app jenkins --out D:\rendered\k8s
   ```

   It writes `<cluster>-daemonset-values.yaml` and `<cluster>-cluster-values.yaml` for each cluster of the app
   (`--component <id>` for one cluster). The image is `SENTINEL_K8S_COLLECTOR_IMAGE` with the collector version from
   `deploy/versions.json`; point it at your internal registry mirror if the cluster cannot pull from Docker Hub.

2. In the collector namespace, create the ingest token Secret (name `SENTINEL_K8S_INGEST_TOKEN_SECRET_NAME`,
   default `sentinel-ingest-token`, key `token`), for example from CyberArk with the Secrets Provider for Kubernetes.

3. Install both releases (the chart can come from your Helm mirror instead of the public repository):

   ```bash
   helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts
   helm upgrade --install sentinel-k8s-nodes open-telemetry/opentelemetry-collector -n <namespace> -f <cluster>-daemonset-values.yaml
   helm upgrade --install sentinel-k8s-cluster open-telemetry/opentelemetry-collector -n <namespace> -f <cluster>-cluster-values.yaml
   ```

   Roll back with `helm rollback sentinel-k8s-nodes` / `helm rollback sentinel-k8s-cluster`.
