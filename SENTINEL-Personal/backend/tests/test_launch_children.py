from pathlib import Path
from types import SimpleNamespace

from sentinel.collect.gateway_env import gateway_secret_map, resolve_env
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore

INV = Path(__file__).parents[2] / "fixtures/inventory-example"


def _store():
    st = InventoryStore(INV)
    st.reload()
    return st


def test_every_env_reference_in_gateway_yaml_gets_a_secret(tmp_path):
    import re

    from sentinel.collect.gateway_config import render_gateway_config

    store = _store()
    settings = Settings(inventory_dir=INV)
    cfg = render_gateway_config(store.current, settings)
    referenced = set(re.findall(r"\$\{env:([A-Za-z_][A-Za-z0-9_]*)\}", cfg))
    assert referenced, "gateway config should reference secrets"
    assert referenced <= set(gateway_secret_map(settings, store.current))


def test_missing_secret_is_named_and_values_are_child_only(monkeypatch, tmp_path):
    import os

    from sentinel import launch

    store = _store()
    settings = Settings(inventory_dir=INV, environment="staging", gateway_config_path=tmp_path / "gw.yaml",
                        otelcol_bin="otelcol")
    wanted = gateway_secret_map(settings, store.current)
    env, missing = resolve_env(wanted, lambda n: (_ for _ in ()).throw(KeyError(n)) if n == "clickhouse-write-password" else "v-" + n)
    assert missing == ["clickhouse-write-password"]
    assert env["SENTINEL_INGEST_TOKEN"] == "v-SENTINEL_INGEST_TOKEN"

    monkeypatch.setattr(launch, "_child_secrets", lambda s, w: {"SENTINEL_INGEST_TOKEN": "tok"})
    seen = {}

    def popen(cmd, env):
        seen["cmd"], seen["env"] = cmd, env
        return SimpleNamespace(wait=lambda: 0)

    assert launch.run_gateway(settings, popen=popen) == 0
    assert seen["cmd"] == ["otelcol", f"--config={tmp_path / 'gw.yaml'}"]
    assert seen["env"]["SENTINEL_INGEST_TOKEN"] == "tok"
    assert "SENTINEL_INGEST_TOKEN" not in os.environ or os.environ["SENTINEL_INGEST_TOKEN"] != "tok"
    assert (tmp_path / "gw.yaml").exists()


def test_prod_refuses_to_start_without_secrets(monkeypatch):
    import pytest

    from sentinel import launch
    import sentinel.secrets as sec

    monkeypatch.setattr(sec, "configure_secrets", lambda s: None)
    monkeypatch.setattr(sec, "get_secret", lambda n: (_ for _ in ()).throw(KeyError(n)))
    with pytest.raises(SystemExit, match="victoria-password"):
        launch._child_secrets(Settings(environment="staging").model_copy(update={"environment": "prod"}),
                              {"httpAuth_password": "victoria-password"})


def test_victoriametrics_password_never_on_command_line(monkeypatch):
    from sentinel import launch

    monkeypatch.setattr(launch, "_child_secrets", lambda s, w: {"httpAuth_password": "s3cret"})
    seen = {}

    def popen(cmd, env):
        seen["cmd"], seen["env"] = cmd, env
        return SimpleNamespace(wait=lambda: 0)

    launch.run_victoriametrics(Settings(tls_certfile="c.pem", tls_keyfile="k.pem"), popen=popen)
    assert "s3cret" not in " ".join(seen["cmd"])
    assert "-envflag.enable" in seen["cmd"] and "-httpAuth.username=sentinel" in seen["cmd"]
    assert seen["env"]["httpAuth_password"] == "s3cret"
