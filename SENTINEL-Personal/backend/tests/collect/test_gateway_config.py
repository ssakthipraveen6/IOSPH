from pathlib import Path
import pytest
import yaml

from sentinel.collect.gateway_config import render_gateway_config
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from tests.conftest import copy_example_hosts


@pytest.fixture
def inv(tmp_path):
    example_dir = Path(__file__).parents[3] / "fixtures/inventory-example"
    (tmp_path / "shared.yaml").write_text((example_dir / "shared.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    (apps_dir / "jenkins.yaml").write_text((example_dir / "apps/jenkins.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    copy_example_hosts(apps_dir)
    store = InventoryStore(tmp_path)
    assert store.reload().errors == []
    return store.current


@pytest.fixture
def settings(tmp_path):
    return Settings(
        environment="staging",
        inventory_dir=tmp_path,
        victoria_nodes=["http://vm1:8428", "http://vm2:8428"],
        clickhouse_nodes=["https://ch1:8443", "https://ch2:8443"],
        clickhouse_cluster="sentinel",
    )


def test_metrics_go_to_both_victoria_nodes(inv, settings):
    cfg = yaml.safe_load(render_gateway_config(inv, settings))
    exps = cfg["service"]["pipelines"]["metrics"]["exporters"]
    assert exps == ["prometheusremotewrite/vm1", "prometheusremotewrite/vm2"]
    assert all(cfg["exporters"][e]["remote_write_queue"]["enabled"] for e in exps)


def test_logs_use_replicated_table_with_30_day_ttl_and_failover(inv, settings):
    cfg = yaml.safe_load(render_gateway_config(inv, settings))
    assert cfg["connectors"]["failover/logs"]["priority_levels"] == [["logs/ch1"], ["logs/ch2"]]
    for ch_name in ("clickhouse/ch1", "clickhouse/ch2"):
        ch = cfg["exporters"][ch_name]
        assert ch["logs_table_name"] == "otel_logs"
        assert ch["ttl"] == "720h"
        assert ch["cluster_name"] == "sentinel"
        assert "Replicated" in ch["table_engine"]["name"]
        assert ch["sending_queue"]["storage"] == "file_storage/buffer"


def test_postgres_receiver_per_database_component(inv, settings):
    cfg = yaml.safe_load(render_gateway_config(inv, settings))
    assert "postgresql/jenkins-db" in cfg["receivers"]
    assert "${env:" in cfg["receivers"]["postgresql/jenkins-db"]["password"]


def test_gateway_has_clickhouse_credentials_and_wal(inv, settings):
    cfg = yaml.safe_load(render_gateway_config(inv, settings))
    for ch_name in ("clickhouse/ch1", "clickhouse/ch2"):
        ch = cfg["exporters"][ch_name]
        assert ch["username"] == "sentinel_rw"
        assert ch["password"] == "${env:SENTINEL_CLICKHOUSE_PASSWORD}"
    for vm_name in ("prometheusremotewrite/vm1", "prometheusremotewrite/vm2"):
        assert "wal" in cfg["exporters"][vm_name]
        assert "directory" in cfg["exporters"][vm_name]["wal"]


def test_avi_request_logs_keep_errors_and_sample_the_rest(inv, settings):
    cfg = yaml.safe_load(render_gateway_config(inv, settings))
    assert cfg["receivers"]["syslog/avi"]["tcp"]["listen_address"] == "0.0.0.0:5514"
    pipes = cfg["service"]["pipelines"]
    errors = pipes["logs/avi_jenkins_errors"]
    sampled = pipes["logs/avi_jenkins_sampled"]
    assert errors["receivers"] == sampled["receivers"] == ["syslog/avi"]
    assert "probabilistic_sampler/avi_jenkins" not in errors["processors"]
    assert "probabilistic_sampler/avi_jenkins" in sampled["processors"]
    assert cfg["processors"]["probabilistic_sampler/avi_jenkins"]["sampling_percentage"] == 5  # jenkins.yaml
    keep = cfg["processors"]["filter/avi_jenkins_keep"]["logs"]["log_record"]
    rest = cfg["processors"]["filter/avi_jenkins_rest"]["logs"]["log_record"]
    # errors pipeline drops non-errors; sampled pipeline drops errors, so nothing is counted twice
    assert keep[1] == f"not ({rest[1]})"
    assert '"Jenkins Avi VIP"' in keep[0]
    assert errors["exporters"] == sampled["exporters"] == ["failover/logs"]


def test_no_avi_receiver_without_avi_log_rule(inv, settings):
    for app in inv.apps.values():
        app.log_rules = [r for r in app.log_rules if r.source != "avi"]
    cfg = yaml.safe_load(render_gateway_config(inv, settings))
    assert "syslog/avi" not in cfg["receivers"]
