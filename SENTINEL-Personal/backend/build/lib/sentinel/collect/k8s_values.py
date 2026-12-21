from pathlib import Path
from jinja2 import Environment, FileSystemLoader

from sentinel.config import Settings
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import Component

_TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=False,
)


def _otel_version() -> str:
    import json

    path = Path(__file__).resolve().parents[3] / "deploy" / "versions.json"
    try:
        return str(json.loads(path.read_text(encoding="utf-8"))["otelcol_contrib"])
    except Exception:
        return "0.160.0"


def render_k8s_values(
    component: Component,
    inventory: Inventory,
    settings: Settings,
) -> tuple[str, str]:
    """Render Helm values for the OpenTelemetry daemonset and cluster-collector charts."""
    app_id = ""
    app_env = None
    namespaces: list[str] = []
    for aid, app_file in inventory.apps.items():
        if any(c.id == component.id for c in app_file.components):
            app_id = aid
            app_env = app_file.env
            for rule in app_file.log_rules:
                if rule.source == "kubernetes":
                    namespaces.extend(rule.namespaces)
            break

    ctx = {
        "app": app_id,
        "component": f"{app_id}/{component.id}",
        # The cluster's own environment, so its data shows under the right PROD/STG toggle.
        "env": getattr(component, "env", None) or app_env or getattr(settings, "inventory_default_env", None) or settings.environment,
        "namespaces": sorted(set(namespaces)),
        "ingest_vip": settings.ingest_vip,
        "ingest_fallbacks": settings.ingest_fallbacks,
        "image_repository": settings.k8s_collector_image,
        "otel_version": _otel_version(),
        "token_secret_name": settings.k8s_ingest_token_secret_name,
    }
    ds = _TEMPLATES.get_template("k8s-daemonset-values.yaml.j2").render(**ctx)
    cl = _TEMPLATES.get_template("k8s-cluster-values.yaml.j2").render(**ctx)
    return ds, cl
