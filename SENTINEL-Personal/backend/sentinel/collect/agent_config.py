import hashlib
import logging
from pathlib import Path
from jinja2 import Environment, FileSystemLoader

from sentinel.config import Settings
from sentinel.inventory.loader import Inventory

log = logging.getLogger(__name__)


class UnknownHost(KeyError):
    """Raised when no inventory component or node group lists the requested host."""


_TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=False,
)


def _find_host(host: str, inventory: Inventory):
    """The app and the component (or, failing that, node group) that lists ``host``."""
    for app_id, app_file in inventory.apps.items():
        for comp in app_file.components:
            if host in comp.hosts:
                return app_file, comp
    for app_id, app_file in inventory.apps.items():
        for grp in app_file.node_groups:
            if host in grp.hosts:
                return app_file, grp
    raise UnknownHost(f"Host '{host}' is not listed in any component or node group")


def render_probe_config(
    host: str,
    inventory: Inventory,
    settings: Settings,
    os_family: str = "windows",
) -> str | None:
    """Render probe.json for a host if its component or node group configures probe."""
    import json

    app_file, comp = _find_host(host, inventory)
    # Every host agent runs the probe. Without a probe: block only the basic
    # checks run (heartbeat, NTP, handles, TCP, packages).
    from sentinel.inventory.models import ProbeConfig

    from sentinel.setup_check import is_placeholder

    probe = comp.probe or ProbeConfig()
    payload = {
        "host": host,
        "app": app_file.app,
        "component": f"{app_file.app}/{comp.id}",
        "otlp_endpoint": "http://127.0.0.1:4318",
        "localhost_url": probe.localhost_url,
        "nas_paths": list(probe.nas_paths),
        "nas_write_dir": probe.nas_write_dir,
        "watch_paths": list(probe.watch_paths.get(os_family, [])),
        "packages": probe.packages,
        "interval_seconds": probe.interval_seconds,
        "sbom_url": f"{settings.public_url.rstrip('/')}/api/ingest/sbom" if settings.public_url else None,
        "connections": probe.connections,
        "connections_url": f"{settings.public_url.rstrip('/')}/api/ingest/connections" if settings.public_url else None,
        "ignore_ports": list(probe.ignore_ports),
        # Jenkins agent launch scripts the probe reads for controller URL + agent name (never -secret).
        "jenkins_agent_files": [p for p in probe.jenkins_agent_files if p and not is_placeholder(p)],
        # Final plan D3: services that must be running on this host.
        "services": [s for s in probe.services if s and not is_placeholder(s)],
        # Final plan D1: network paths from this host's group (first 3 hosts of the group only).
        "paths": _probe_paths(host, app_file, comp, inventory, settings),
        "ntp_server": settings.ntp_server or None,
        "ccp_url": settings.ccp_url or None,
        "ccp_app_id": settings.agent_ccp_app_id or None,
        "ccp_safe": settings.agent_ccp_safe or None,
        "ccp_object": settings.agent_ccp_object or None,
        "ccp_client_cert": (settings.agent_ccp_client_cert_windows if os_family == "windows" else settings.agent_ccp_client_cert_linux) if settings.ccp_url else None,
        "ccp_client_key": (settings.agent_ccp_client_key_windows if os_family == "windows" else settings.agent_ccp_client_key_linux) if settings.ccp_url else None,
        "ca_bundle": (settings.agent_ca_bundle_windows if os_family == "windows" else settings.agent_ca_bundle_linux) or None,
    }
    return json.dumps(payload, indent=2)


def _probe_paths(host: str, app_file, comp, inventory: Inventory, settings: Settings) -> list[dict]:
    from sentinel.inventory.paths import derive_paths, load_manual_paths, probe_paths_for_host

    try:
        manual = load_manual_paths(getattr(settings, "inventory_dir", None))
    except Exception as exc:  # noqa: BLE001 - a broken connectivity.yaml must not stop the agent config
        log.warning("connectivity.yaml ignored (derived paths still used): %s", exc)
        manual = []
    return probe_paths_for_host(host, f"{app_file.app}/{comp.id}", list(comp.hosts), derive_paths(inventory, manual))


DEFAULT_MULTILINE_START = r"^(\d{4}-\d{2}-\d{2}|\[\d{4}-\d{2}-\d{2}|\d{2}:\d{2}:\d{2})"


def render_agent_config(
    host: str,
    inventory: Inventory,
    settings: Settings,
    os_family: str = "windows",
) -> str:
    """Render an OpenTelemetry Collector agent config for a given host."""
    app_file, comp = _find_host(host, inventory)
    template_name = "agent-windows.yaml.j2" if os_family == "windows" else "agent-linux.yaml.j2"
    tpl = _TEMPLATES.get_template(template_name)

    min_level = "WARN"
    file_paths: list[dict[str, str]] = []
    for rule in app_file.log_rules:
        if rule.source in ("windowseventlog", "journald"):
            min_level = rule.min_level
        elif rule.source.startswith("/") or ":\\" in rule.source:
            file_paths.append(
                {
                    "path": rule.source,
                    "multiline_start": rule.multiline_start or DEFAULT_MULTILINE_START,
                }
            )

    from pathlib import Path
    from sentinel.discover.technology import load_technologies_file

    tech_rules = load_technologies_file(Path(settings.inventory_dir) / "technologies.yaml")
    app_procs = list(getattr(app_file, "processes", []) or [])
    if not app_procs:
        pack_key = (app_file.pack or app_file.app).lower()
        app_procs = list(tech_rules.get(pack_key, []))
    process_allowlist = sorted({*app_procs, "otelcol", "otelcol.exe", "sentinel-probe", "sentinel-probe.exe"})

    site = (
        getattr(inventory, "host_site", {}).get(host)
        or getattr(comp, "site", None)
        or getattr(app_file, "site", None)
        or "primary"
    )
    rendered = tpl.render(
        host=host,
        app=app_file.app,
        component=f"{app_file.app}/{comp.id}",
        # The host's own environment, so its metrics and logs show under the right PROD/STG toggle.
        env=comp.env or app_file.env or getattr(settings, "inventory_default_env", None) or settings.environment,
        site=site,
        min_level=min_level,
        keep_unparsed=getattr(comp, "keep_unparsed", False) or any(r.keep_unparsed for r in app_file.log_rules),
        file_paths=file_paths,
        ingest_vip=settings.ingest_vip,
        ingest_fallbacks=settings.ingest_fallbacks,
        probe_enabled=True,
        traces=host_runs_tracing(app_file, comp),
        process_allowlist=process_allowlist,
        config_hash="__CONFIG_HASH__",
    )
    cfg_hash = hashlib.sha256(rendered.encode("utf-8")).hexdigest()[:12]
    return rendered.replace("__CONFIG_HASH__", cfg_hash)


def host_runs_tracing(app_file, comp) -> bool:
    """True when the app has tracing on and this host's component runs the Java agent."""
    tr = getattr(app_file, "tracing", None)
    if tr is None or not tr.enabled or comp.kind != "server":
        return False
    return not tr.components or comp.id in tr.components
