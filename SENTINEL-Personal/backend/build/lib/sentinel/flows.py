from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from sentinel.collect.gateway_config import database_endpoint
from sentinel.config import Settings
from sentinel.inventory.loader import Inventory


# ClickHouse servers (infra/pre-req/03-clickhouse-rhel): Keeper client port over TLS
# (config.d/cluster.xml.tmpl <zookeeper>; 9234 is Keeper's own Raft port) and the
# interserver HTTP port replicas fetch data parts from (ClickHouse default 9009).
CLICKHOUSE_KEEPER_PORT = 9281
CLICKHOUSE_INTERSERVER_PORT = 9009


@dataclass(frozen=True)
class Flow:
    """Network flow required by SENTINEL."""

    name: str
    source: str
    dest_host: str
    dest_port: int
    protocol: Literal["https", "http", "tcp", "udp", "ldaps", "smtp", "postgres", "syslog"]
    purpose: str


def _parse_url(raw: str, default_port: int = 443) -> tuple[str, int, str]:
    if raw[:5].upper() == "FILL-" and "://" in raw:
        raw = raw[5:]  # "FILL-https://host" example: keep the scheme and port for the flow list
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = parsed.hostname or raw
    scheme = parsed.scheme or "https"
    if parsed.port:
        port = parsed.port
    elif scheme == "http":
        port = 80
    elif scheme == "ldap":
        port = 389
    elif scheme == "ldaps":
        port = 636
    elif scheme.startswith("postgres"):
        port = 5432
    else:
        port = default_port
    return host, port, scheme


def _pg_host_port(url: str) -> tuple[str, int]:
    """Host and port of the PostgreSQL URL, including the libpq `?host=...&port=...` form."""
    from sqlalchemy.engine import make_url

    try:
        u = make_url(url)
    except Exception:
        host, port, _ = _parse_url(url, 5432)
        return host, port
    host = u.host or str(u.query.get("host") or "localhost")
    port = u.port or int(u.query.get("port") or 5432)
    return host, port


def all_flows(settings: Settings, inventory: Inventory) -> list[Flow]:
    """Build the complete list of outbound and inbound flows from settings and inventory."""
    flows: list[Flow] = []

    # Inbound flows
    flows.append(Flow("avi_vip→api", "Avi VIP", "sentinel-api", 8443, "https", "User & API traffic"))
    flows.append(Flow("collectors→gateway", "Host/K8s collectors", "sentinel-gateway", 4318, "http", "OTLP ingest"))
    if settings.public_url:
        h, p, sch = _parse_url(settings.public_url, 443)
        flows.append(Flow("probes→sentinel_url", "Host probes", h, p, "https" if sch == "https" else "http",
                          "Package list (SBOM) and connections upload"))
    flows.append(Flow("avi→gateway_syslog", "Avi SE", "sentinel-gateway", settings.avi_syslog_port, "syslog",
                      "Avi request logs"))

    # PostgreSQL
    pg_host, pg_port = _pg_host_port(settings.database_url)
    flows.append(Flow("api_worker→postgres", "API & Worker", pg_host, pg_port, "postgres", "State & audit DB"))

    # LDAP
    ld_host, ld_port, ld_scheme = _parse_url(settings.ldap_url, 636)
    flows.append(
        Flow("api→ldap", "API", ld_host, ld_port, "ldaps" if ld_scheme == "ldaps" else "tcp", "AD authentication")
    )

    # VictoriaMetrics nodes
    for idx, vm in enumerate(settings.victoria_nodes, start=1):
        h, p, sch = _parse_url(vm, 8428)
        proto: Literal["https", "http"] = "https" if sch == "https" else "http"
        flows.append(Flow(f"api_worker→victoria_{idx}", "API & Worker", h, p, proto, "Metrics query/write"))
        flows.append(Flow(f"gateway→victoria_{idx}", "Gateway", h, p, proto, "Prometheus remote write"))

    # ClickHouse nodes
    ch_hosts = [_parse_url(ch, 8443)[0] for ch in settings.clickhouse_nodes]
    for idx, ch in enumerate(settings.clickhouse_nodes, start=1):
        h, p, sch = _parse_url(ch, 8443)
        proto_ch: Literal["https", "http"] = "https" if sch == "https" else "http"
        flows.append(Flow(f"api_worker→clickhouse_{idx}", "API & Worker", h, p, proto_ch, "Log query"))
        flows.append(Flow(f"gateway→clickhouse_{idx}", "Gateway", h, p, proto_ch, "Log insert"))
        flows.append(Flow(f"clickhouse_{idx}→keeper", h, "clickhouse-keeper", CLICKHOUSE_KEEPER_PORT, "tcp",
                          "Replication keeper (TLS)"))
        for jdx, other in enumerate(ch_hosts, start=1):
            if jdx != idx and other != h:
                flows.append(Flow(f"clickhouse_{idx}→clickhouse_{jdx}", h, other, CLICKHOUSE_INTERSERVER_PORT, "http",
                                  "Replica data exchange (interserver)"))

    # CyberArk
    if settings.ccp_url:
        h, p, _ = _parse_url(settings.ccp_url, 443)
        flows.append(Flow("all→cyberark_ccp", "API/Worker/Launcher", h, p, "https", "Secret retrieval"))
    if settings.conjur_url:
        h, p, _ = _parse_url(settings.conjur_url, 443)
        flows.append(Flow("all→conjur", "API/Worker/Launcher", h, p, "https", "Secret retrieval"))
    if settings.ccp_url and settings.agent_ccp_app_id:
        h, p, _ = _parse_url(settings.ccp_url, 443)
        flows.append(Flow("agents→cyberark_ccp", "Host agents", h, p, "https",
                          "Ingest token for each host agent (host client certificate)"))

    # Optional integrations
    if settings.servicenow_url:
        h, p, _ = _parse_url(settings.servicenow_url, 443)
        flows.append(Flow("api_worker→servicenow", "API & Worker", h, p, "https", "ITSM incidents & changes"))
    if settings.avi_url:
        h, p, _ = _parse_url(settings.avi_url, 443)
        flows.append(Flow("worker→avi", "Worker", h, p, "https", "Avi virtual service poll"))
    if settings.smtp_host:
        flows.append(Flow("api_worker→smtp", "API & Worker", settings.smtp_host, settings.smtp_port, "smtp",
                          "Alert & report emails"))
    if settings.ai_base_url:
        h, p, _ = _parse_url(settings.ai_base_url, 443)
        flows.append(Flow("api→ai", "API", h, p, "https", "Internal AI completions"))
    if settings.nas_rest_url:
        h, p, _ = _parse_url(settings.nas_rest_url, 443)
        flows.append(Flow("worker→nas", "Worker", h, p, "https", "NAS storage poll"))
    if settings.sso_enabled and settings.sso_issuer:
        h, p, _ = _parse_url(settings.sso_issuer, 443)
        flows.append(Flow("api→sso", "API", h, p, "https", "SSO sign-in (OpenID Connect discovery, token, userinfo)"))
    if settings.jira_url:
        h, p, _ = _parse_url(settings.jira_url, 443)
        flows.append(Flow("worker→jira", "Worker", h, p, "https", "Open Jira issues (read only)"))
    if settings.github_api_url:
        h, p, _ = _parse_url(settings.github_api_url, 443)
        flows.append(Flow("worker→github", "Worker", h, p, "https", "Open GitHub issues (read only)"))
    if settings.dynatrace_url:
        h, p, _ = _parse_url(settings.dynatrace_url, 443)
        flows.append(Flow("worker→dynatrace", "Worker", h, p, "https", "Open Dynatrace problems (read only)"))
    if settings.rota_url:
        h, p, _ = _parse_url(settings.rota_url, 443)
        flows.append(Flow("worker→wiki", "Worker", h, p, "https", "On-call rota workbook from the wiki"))
    if settings.jenkins_url:
        h, p, _ = _parse_url(settings.jenkins_url, 443)
        flows.append(Flow("api→jenkins", "API", h, p, "https", "Start fix-action jobs"))
    if settings.ntp_server:
        flows.append(Flow("probe→ntp", "Windows host probes", settings.ntp_server, 123, "udp", "NTP offset check"))

    # Inventory app URLs, databases and fix-action hosts. Apps and components switched off
    # in YAML are not polled, so they need no flow.
    for app_id, app_file in sorted(inventory.apps.items()):
        if not app_file.enabled:
            continue
        for comp in app_file.components:
            if not comp.enabled:
                continue
            if comp.kind == "database":
                h, p = database_endpoint(comp.id, comp)
                proto_db: Literal["postgres", "tcp"] = "postgres" if comp.engine == "postgresql" else "tcp"
                flows.append(Flow(f"gateway→{app_id}_{comp.id}", "Gateway", h, p, proto_db,
                                  f"{app_file.name} database metrics ({comp.engine})"))
                if comp.engine == "postgresql" and comp.hosts:
                    flows.append(Flow(f"worker→{app_id}_{comp.id}", "Worker", comp.hosts[0], comp.port or 5432,
                                      "postgres", f"{app_file.name} query statistics (pg_stat_statements)"))
            if comp.kind == "k8s_cluster" and comp.api_url:
                h, p, _ = _parse_url(comp.api_url, 443)
                flows.append(Flow(f"worker→{app_id}_{comp.id}_k8s", "Worker", h, p, "https",
                                  f"{app_file.name} Kubernetes API (volume discovery)"))
            if comp.kind == "url" and comp.hosts:
                h, p, sch = _parse_url(comp.hosts[0], 443)
                proto_u: Literal["https", "http"] = "https" if sch == "https" else "http"
                flows.append(Flow(f"worker→{app_id}_url", "Worker", h, p, proto_u, f"{app_file.name} health & poll"))
                if comp.admin_port:
                    flows.append(Flow(f"worker→{app_id}_{comp.id}_admin", "Worker", h, comp.admin_port, proto_u,
                                      f"{app_file.name} admin port /healthcheck"))
            if comp.kind == "nas_share" and comp.protocol == "snmp" and comp.filer_host:
                flows.append(Flow(f"worker→{comp.filer_host}_snmp", "Worker", comp.filer_host, comp.port or 161, "udp",
                                  f"{app_file.name} NAS capacity (SNMP v2c)"))
            if comp.fix_actions and comp.hosts:
                for host in comp.hosts:
                    flows.append(Flow(f"api→{host}_winrm", "API", host, 5986, "https", "WinRM fix execution"))
                    flows.append(Flow(f"api→{host}_ssh", "API", host, 22, "tcp", "SSH fix execution"))

    # Shared directory checks (shared.yaml kind ldap / sso), each on its own host
    for sid, item in sorted(inventory.shared.items()):
        if not item.enabled:
            continue
        if item.kind == "ldap" and item.host:
            port = item.port or (636 if item.use_ssl else 389)
            flows.append(Flow(f"worker→{sid}_ldap", "Worker", item.host, port, "ldaps" if item.use_ssl else "tcp",
                              f"{item.name}: LDAP bind check"))
        if item.kind == "sso" and item.metadata_url:
            h, p, _ = _parse_url(item.metadata_url, 443)
            flows.append(Flow(f"worker→{sid}_sso", "Worker", h, p, "https", f"{item.name}: federation metadata check"))
            if item.oidc_token_url and item.oidc_client_id:
                h, p, _ = _parse_url(item.oidc_token_url, 443)
                flows.append(Flow(f"worker→{sid}_oidc", "Worker", h, p, "https", f"{item.name}: OIDC token check"))

    return flows


def render_ports_md(flows: list[Flow]) -> str:
    """Render flows as a Markdown ports table."""
    lines = [
        "# SENTINEL Network Ports",
        "",
        "| Flow | Source | Destination | Port | Protocol | Purpose |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for f in flows:
        lines.append(f"| `{f.name}` | {f.source} | `{f.dest_host}` | {f.dest_port} | {f.protocol} | {f.purpose} |")
    lines.append("")
    return "\n".join(lines)
