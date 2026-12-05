from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from sentinel.config import Settings
from sentinel.inventory.loader import Inventory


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
    flows.append(Flow("avi→gateway_syslog", "Avi SE", "sentinel-gateway", 5514, "syslog", "Avi request logs"))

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
    for idx, ch in enumerate(settings.clickhouse_nodes, start=1):
        h, p, sch = _parse_url(ch, 8443)
        proto_ch: Literal["https", "http"] = "https" if sch == "https" else "http"
        flows.append(Flow(f"api_worker→clickhouse_{idx}", "API & Worker", h, p, proto_ch, "Log query"))
        flows.append(Flow(f"gateway→clickhouse_{idx}", "Gateway", h, p, proto_ch, "Log insert"))
        flows.append(Flow(f"clickhouse_{idx}→keeper", h, "clickhouse-keeper", 9234, "tcp", "Replication keeper"))

    # CyberArk
    if settings.ccp_url:
        h, p, _ = _parse_url(settings.ccp_url, 443)
        flows.append(Flow("all→cyberark_ccp", "API/Worker/Launcher", h, p, "https", "Secret retrieval"))
    if settings.conjur_url:
        h, p, _ = _parse_url(settings.conjur_url, 443)
        flows.append(Flow("all→conjur", "API/Worker/Launcher", h, p, "https", "Secret retrieval"))

    # Optional integrations
    if settings.servicenow_url:
        h, p, _ = _parse_url(settings.servicenow_url, 443)
        flows.append(Flow("api_worker→servicenow", "API & Worker", h, p, "https", "ITSM incidents & changes"))
    if settings.avi_url:
        h, p, _ = _parse_url(settings.avi_url, 443)
        flows.append(Flow("worker→avi", "Worker", h, p, "https", "Avi virtual service poll"))
    if settings.smtp_host:
        flows.append(Flow("api_worker→smtp", "API & Worker", settings.smtp_host, 25, "smtp", "Alert & report emails"))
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

    # Inventory app URLs and fix-action hosts
    for app_id, app_file in sorted(inventory.apps.items()):
        for comp in app_file.components:
            if comp.kind == "url" and comp.hosts:
                h, p, sch = _parse_url(comp.hosts[0], 443)
                proto_u: Literal["https", "http"] = "https" if sch == "https" else "http"
                flows.append(Flow(f"worker→{app_id}_url", "Worker", h, p, proto_u, f"{app_file.name} health & poll"))
            if comp.kind == "nas_share" and comp.protocol == "snmp" and comp.filer_host:
                flows.append(Flow(f"worker→{comp.filer_host}_snmp", "Worker", comp.filer_host, comp.port or 161, "udp",
                                  f"{app_file.name} NAS capacity (SNMP v2c)"))
            if comp.fix_actions and comp.hosts:
                for host in comp.hosts:
                    flows.append(Flow(f"api→{host}_winrm", "API", host, 5986, "https", "WinRM fix execution"))
                    flows.append(Flow(f"api→{host}_ssh", "API", host, 22, "tcp", "SSH fix execution"))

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
