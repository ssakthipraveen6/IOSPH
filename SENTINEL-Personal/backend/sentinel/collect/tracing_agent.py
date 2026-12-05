"""Settings for the OpenTelemetry Java agent on the servers of an app with ``tracing.enabled``.

The Java agent sends spans to the SENTINEL agent already on the same server
(http://127.0.0.1:4318), which adds the app and component labels and forwards them to
the gateway with the ingest token. So no token or gateway address goes into the app's
own settings. Sampling happens at the gateway (errors and slow requests always kept),
so the Java agent sends every span.
"""
from __future__ import annotations

from sentinel.inventory.loader import Inventory

JAR_WINDOWS = r"C:\sentinel\agent\opentelemetry-javaagent.jar"
JAR_LINUX = "/opt/sentinel/agent/opentelemetry-javaagent.jar"


def tracing_hosts(app_id: str, inventory: Inventory) -> list[tuple[str, str]]:
    """(host, component id) for every server that should run the Java agent."""
    from sentinel.collect.agent_config import host_runs_tracing

    app = inventory.apps[app_id]
    out = []
    for comp in app.components:
        if comp.enabled and host_runs_tracing(app, comp):
            out += [(h, comp.id) for h in comp.hosts]
    return out


def render_tracing_env(app_id: str, comp_id: str, host: str, inventory: Inventory, env_name: str, os_family: str) -> str:
    app = inventory.apps[app_id]
    tr = app.tracing
    jar = JAR_WINDOWS if os_family == "windows" else JAR_LINUX
    attrs = f"sentinel.app={app_id},sentinel.component={app_id}/{comp_id},deployment.environment={env_name},host.name={host}"
    lines = [
        f"# OpenTelemetry Java agent for {app.name} ({app_id}/{comp_id}) on {host}.",
        "# Add these to the service's environment (or JVM options) through a change, then restart it.",
        f"JAVA_TOOL_OPTIONS=-javaagent:{jar}",
        f"OTEL_SERVICE_NAME={tr.service_name or app_id}",
        f"OTEL_RESOURCE_ATTRIBUTES={attrs}",
        "OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318",
        "OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf",
        "OTEL_TRACES_EXPORTER=otlp",
        # SENTINEL's host agent already collects metrics and logs.
        "OTEL_METRICS_EXPORTER=none",
        "OTEL_LOGS_EXPORTER=none",
        "OTEL_TRACES_SAMPLER=parentbased_always_on",
        # Keep request and response bodies, headers and SQL values out of spans.
        "OTEL_INSTRUMENTATION_COMMON_DB_STATEMENT_SANITIZER_ENABLED=true",
        "OTEL_INSTRUMENTATION_HTTP_SERVER_CAPTURE_REQUEST_HEADERS=",
        "OTEL_INSTRUMENTATION_HTTP_CLIENT_CAPTURE_REQUEST_HEADERS=",
    ]
    return "\n".join(lines) + "\n"
