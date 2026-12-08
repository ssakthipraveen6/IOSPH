from pathlib import Path

from sentinel.collect.agent_config import render_agent_config
from sentinel.collect.tracing_agent import render_all_java_on_host, render_tracing_env
from sentinel.config import Settings
from sentinel.discover.technology import detect, load_technologies_file
from sentinel.inventory.loader import InventoryStore

ROOT = Path(__file__).parents[3]


def test_technology_detection():
    rules = load_technologies_file(ROOT / "fixtures/inventory-demo" / "technologies.yaml")
    found = detect(["/usr/bin/java", "postgres.exe", "otelcol"], rules)
    assert found == ["java", "postgres"]


def test_agent_config_includes_process_filter_and_drops_pid():
    inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory
    s = Settings(environment="staging", _env_file=None)
    cfg = render_agent_config("demo-jnk-ctl-01", inv, s, os_family="linux")
    assert "filter/process_top" in cfg
    assert "transform/process_trim" in cfg
    assert 'delete_key(attributes, "process.pid")' in cfg


def test_tracing_metrics_only_and_internal_only_guard():
    inv = InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory
    env_txt = render_tracing_env("demo-jenkins", "controller-1", "demo-jnk-ctl-01", inv, "stg_demo", "linux", metrics_only=True)
    assert "OTEL_TRACES_EXPORTER=none" in env_txt
    assert "OTEL_METRICS_EXPORTER=otlp" in env_txt
    assert "OTEL_INSTRUMENTATION_RUNTIME_TELEMETRY_ENABLED=true" in env_txt

    import pytest
    with pytest.raises(ValueError, match="Refusing host-wide JAVA_TOOL_OPTIONS"):
        render_all_java_on_host("demo-jenkins", "controller-1", "demo-jnk-ctl-01", inv, "stg_demo", "linux")
