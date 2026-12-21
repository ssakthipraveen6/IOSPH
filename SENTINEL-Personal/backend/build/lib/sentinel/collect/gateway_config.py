from pathlib import Path
import socket
from typing import Any
from jinja2 import Environment, FileSystemLoader

from sentinel.config import Settings
from sentinel.inventory.loader import Inventory

_TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=False,
)

DB_DEFAULT_PORTS = {"postgresql": 5432, "oracle": 1521, "sqlserver": 1433}


def database_endpoint(comp_id: str, comp: Any) -> tuple[str, int]:
    """Host and port the gateway's receiver for one database connects to (also used by `sentinel ports`)."""
    engine = getattr(comp, "engine", "postgresql")
    port = getattr(comp, "port", None) or DB_DEFAULT_PORTS[engine]
    host = comp.hosts[0] if comp.hosts else comp_id
    return host, port


def render_gateway_config(
    inventory: Inventory,
    settings: Settings,
    switches: Any = None,
) -> str:
    """Render the OpenTelemetry Collector gateway configuration."""
    databases = []
    postgres_on = switches.is_on("collector", "postgres") if switches is not None else True
    if postgres_on:
        for cid, comp in sorted(inventory.components.items()):
            if comp.kind == "database":
                app_id, comp_id = cid.split("/", 1)
                app_obj = inventory.apps.get(app_id)
                if not comp.enabled or (app_obj is not None and not app_obj.enabled):
                    continue
                if switches is not None and not switches.is_on("component", cid):
                    continue
                from sentinel.collect.gateway_env import db_env_key

                env_key = db_env_key(app_id, comp_id)
                engine = getattr(comp, "engine", "postgresql")
                receiver_prefix = {"postgresql": "postgresql", "oracle": "oracledb", "sqlserver": "sqlserver"}[engine]
                host, port = database_endpoint(comp_id, comp)
                key = f"{app_id}-{comp_id}"
                databases.append(
                    {
                        "key": key,
                        "app": app_id,
                        "component": cid,
                        "engine": engine,
                        "receiver_name": f"{receiver_prefix}/{key}",
                        "host": host,
                        "port": port,
                        "endpoint": f"{host}:{port}",
                        "env_key": env_key,
                        "username": "sentinel_ro",
                        "service_name": getattr(comp, "service_name", None) or "ORCL",
                        "instance": getattr(comp, "instance", None),
                        "queries": _db_queries(engine),
                    }
                )

    avi_apps = _avi_log_apps(inventory, switches=switches)
    trace_apps = tracing_apps(inventory, switches=switches)
    from sentinel.collect.redaction import ottl_redaction_statements

    redact_stmts = ottl_redaction_statements()

    tpl = _TEMPLATES.get_template("gateway.yaml.j2")
    ch_nodes = settings.clickhouse_nodes or [settings.clickhouse_url]
    return tpl.render(
        victoria_nodes=settings.victoria_nodes,
        site=settings.site,
        # The gateway's own host (the worker renders this file on each node for its local gateway).
        collector_id=socket.gethostname(),
        victoria_auth=bool(settings.victoria_password_secret),
        victoria_user=settings.victoria_user,
        clickhouse_nodes=ch_nodes,
        clickhouse_cluster=settings.clickhouse_cluster,
        clickhouse_user=settings.clickhouse_write_user,
        tls_cert=settings.gateway_tls_certfile or settings.tls_certfile,
        tls_key=settings.gateway_tls_keyfile or settings.tls_keyfile,
        buffer_dir=str(Path(settings.data_dir) / "gateway-buffer").replace("/", "\\"),
        ingest_tokens=settings.ingest_tokens,
        databases=databases,
        avi_apps=avi_apps,
        avi_syslog_port=settings.avi_syslog_port,
        redact_statements=redact_stmts,
        trace_apps=trace_apps,
        trace_slow_ms=min((a["slow_ms"] for a in trace_apps), default=1000),
    )


def tracing_apps(inventory: Inventory, switches: Any = None) -> list[dict]:
    """Apps with ``tracing.enabled`` (and the traces collector switch on): their service names,
    sample rate and slow threshold. Empty means the gateway has no traces pipeline at all."""
    if switches is not None and not switches.is_on("collector", "traces"):
        return []
    out = []
    for app_id, app in sorted(inventory.apps.items()):
        tr = getattr(app, "tracing", None)
        if tr is None or not tr.enabled or not app.enabled:
            continue
        if switches is not None and not switches.is_on("app", app_id):
            continue
        out.append({
            "app": app_id,
            "key": app_id.replace("-", "_"),
            "services": tr.names(app_id),
            "sample_pct": tr.sample_pct,
            "slow_ms": tr.slow_ms,
        })
    return out


_SQLQUERY_DRIVER = {"postgresql": "postgres", "oracle": "oracle", "sqlserver": "sqlserver"}


def _db_queries(engine: str) -> dict[str, Any]:
    """Fixed monitoring queries for one engine (templates/db-queries/<engine>.yaml)."""
    import yaml

    path = Path(__file__).parent / "templates" / "db-queries" / f"{engine}.yaml"
    items = yaml.safe_load(path.read_text(encoding="utf-8")) or [] if path.is_file() else []
    return {"driver": _SQLQUERY_DRIVER[engine], "items": items}


def _ottl_str(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _avi_log_apps(inventory: Inventory, switches: Any = None) -> list[dict]:
    """Apps that ask for Avi request logs, with their virtual service names and sample rate.

    Avi streams client logs (JSON) to the gateway over syslog. Per app, errors
    (status >= 500) and significant logs are always kept; the rest is sampled at
    the app's ``sample_percent``.
    """
    if switches is not None and not switches.is_on("collector", "avi"):
        return []
    out = []
    for app_id, app in sorted(inventory.apps.items()):
        if not app.enabled or (switches is not None and not switches.is_on("app", app_id)):
            continue
        rule = next((r for r in app.log_rules if r.source == "avi"), None)
        if rule is None or not rule.enabled:
            continue
        if switches is not None and not switches.is_on("log_rule", f"{app_id}/{rule.source}"):
            continue
        vs_names = sorted(
            {
                name
                for cid, comp in inventory.components.items()
                if comp.kind == "avi_vs"
                and cid.split("/", 1)[0] == app_id
                and comp.enabled
                and (switches is None or switches.is_on("component", cid))
                for name in (comp.hosts or [comp.name])
            }
        )
        if not vs_names:
            continue
        out.append(
            {
                "app": app_id,
                "key": app_id.replace("-", "_"),
                "vs_match": " or ".join(f'attributes["avi"]["vs_name"] == {_ottl_str(n)}' for n in vs_names),
                "sample_percent": rule.sample_percent,
            }
        )
    return out
