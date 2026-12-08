from pathlib import Path
import pytest
import yaml

from sentinel.collect.agent_config import UnknownHost, render_agent_config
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
        ingest_vip="https://ingest.corp.local:4318",
        ingest_fallbacks=["https://vm1.corp.local:4318", "https://vm2.corp.local:4318"],
    )


def test_windows_host_gets_event_log_with_min_level(inv, settings):
    cfg = yaml.safe_load(render_agent_config("jnk-ctl-01", inv, settings))
    assert "windowseventlog/application" in cfg["receivers"]
    assert "severity_number < SEVERITY_NUMBER_WARN" in yaml.dump(cfg["processors"])


def test_resource_attributes_set(inv, settings):
    cfg = yaml.safe_load(render_agent_config("jnk-ctl-01", inv, settings))
    attrs = {a["key"]: a["value"] for a in cfg["processors"]["resource/sentinel"]["attributes"]}
    assert attrs["sentinel.app"] == "jenkins"
    assert attrs["sentinel.component"] == "jenkins/controller-1"


def test_failover_to_vm_addresses(inv, settings):
    cfg = yaml.safe_load(render_agent_config("jnk-ctl-01", inv, settings))
    assert cfg["connectors"]["failover/metrics"]["priority_levels"] == [
        ["metrics/vip"],
        ["metrics/vm1", "metrics/vm2"],
    ]
    assert cfg["connectors"]["failover/logs"]["priority_levels"] == [
        ["logs/vip"],
        ["logs/vm1", "logs/vm2"],
    ]
    for pname, pipe in cfg["service"]["pipelines"].items():
        if pname.startswith(("metrics/", "logs/")):
            assert len(pipe["exporters"]) == 1
    assert cfg["exporters"]["otlphttp/vip"]["sending_queue"]["storage"] == "file_storage/buffer"


def test_filelog_regex_severity_parser_and_keep_unparsed(inv, settings):
    from sentinel.inventory.models import LogRule

    inv.apps["jenkins"].log_rules.append(LogRule(source="C:\\logs\\app.log", min_level="WARN"))
    cfg = yaml.safe_load(render_agent_config("jnk-ctl-01", inv, settings))
    ops = cfg["receivers"]["filelog/custom_1"]["operators"]
    assert any(op["type"] == "regex_parser" and "(?P<sev>" in op["regex"] for op in ops)
    assert any(op["type"] == "severity_parser" and op["parse_from"] == "attributes.sev" for op in ops)
    conds = cfg["processors"]["filter/minlevel"]["logs"]["log_record"]
    assert any("severity_number == 0" in c for c in conds)

    inv.components["jenkins/controller-1"].keep_unparsed = True
    cfg2 = yaml.safe_load(render_agent_config("jnk-ctl-01", inv, settings))
    conds2 = cfg2["processors"]["filter/minlevel"]["logs"]["log_record"]
    assert any("severity_number != 0" in c for c in conds2)


def test_linux_journald_priority_transform(inv, settings):
    cfg = yaml.safe_load(render_agent_config("jnk-ctl-01", inv, settings, os_family="linux"))
    assert "transform/journald_sev" in cfg["processors"]
    stmts = yaml.dump(cfg["processors"]["transform/journald_sev"])
    assert "PRIORITY" in stmts


def test_no_secret_values_in_output(inv, settings):
    out = render_agent_config("jnk-ctl-01", inv, settings)
    assert "${env:SENTINEL_INGEST_TOKEN}" in out


def test_unknown_host_raises(inv, settings):
    with pytest.raises(UnknownHost):
        render_agent_config("missing-host", inv, settings)


def test_probe_data_reaches_the_pipelines_and_every_host_gets_probe_json(tmp_path):
    """The probe's local OTLP receiver must be in the metrics and logs pipelines."""
    import json as _json
    from pathlib import Path as _P

    import yaml as _yaml

    from sentinel.collect.agent_config import render_agent_config, render_probe_config
    from sentinel.config import Settings as _S
    from sentinel.inventory.loader import InventoryStore as _IS

    store = _IS(_P(__file__).parents[3] / "fixtures/inventory-example")
    store.reload()
    host = next(h for c in store.current.apps["jenkins"].components for h in c.hosts)
    settings = _S(environment="staging", ntp_server="ntp.example.internal", ccp_url="https://ccp", agent_ccp_app_id="SENT", agent_ccp_safe="S")
    for os_family in ("linux", "windows"):
        doc = _yaml.safe_load(render_agent_config(host, store.current, settings, os_family=os_family))
        pipes = doc["service"]["pipelines"]
        assert "otlp" in pipes["metrics"]["receivers"]
        assert "otlp" in pipes["logs"]["receivers"]
        assert doc["service"]["telemetry"]["resource"]["host.name"] == host
        probe = _json.loads(render_probe_config(host, store.current, settings, os_family=os_family))
        assert probe["ntp_server"] == "ntp.example.internal"
        assert probe["ccp_app_id"] == "SENT" and probe["ccp_client_cert"]
