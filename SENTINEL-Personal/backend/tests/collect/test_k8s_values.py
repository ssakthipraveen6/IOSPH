import yaml

from sentinel.collect.k8s_values import render_k8s_values
from sentinel.config import Settings
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component, LogRule


def test_k8s_values_namespaces_and_failover(tmp_path):
    comp = Component(id="k8s", kind="k8s_cluster", name="K8s", owner_group="platform")
    app = AppFile(
        app="app1",
        name="App 1",
        owner_group="platform",
        snow_ci="CI-1",
        components=[comp],
        log_rules=[LogRule(source="kubernetes", namespaces=["prod-app1", "prod-shared"])],
    )
    inv = Inventory(apps={"app1": app}, components={"app1/k8s": comp})
    settings = Settings(
        environment="prod",
        inventory_dir=tmp_path,
        ingest_vip="https://ingest.corp:4318",
        ingest_fallbacks=["https://vm1.corp:4318", "https://vm2.corp:4318"],
    )

    ds_yaml, cluster_yaml = render_k8s_values(comp, inv, settings)
    ds = yaml.safe_load(ds_yaml)
    cl = yaml.safe_load(cluster_yaml)

    assert "k8sattributes" in ds["config"]["processors"]
    assert "kubeletstats" in ds["config"]["receivers"]
    assert ds["config"]["connectors"]["failover/metrics"]["priority_levels"] == [
        ["metrics/vip"],
        ["metrics/vm1", "metrics/vm2"],
    ]
    assert ds["config"]["connectors"]["failover/logs"]["priority_levels"] == [
        ["logs/vip"],
        ["logs/vm1", "logs/vm2"],
    ]
    include_paths = ds["config"]["receivers"]["filelog"]["include"]
    assert any("prod-app1" in p for p in include_paths)
    assert any("prod-shared" in p for p in include_paths)

    assert "k8s_cluster" in cl["config"]["receivers"]
    assert "k8sobjects" in cl["config"]["receivers"]


def test_cli_render_k8s_writes_both_values_files(tmp_path, monkeypatch, capsys):
    from sentinel.cli import main

    inv = tmp_path / "inv"
    (inv / "apps").mkdir(parents=True)
    (inv / "apps" / "app1.yaml").write_text(
        "schema: 2\napp: app1\nname: App 1\nowner_group: ops\nsnow_ci: CI-1\ncomponents:\n"
        "  - {id: k8s-emea, kind: k8s_cluster, name: EMEA cluster, owner_group: ops}\n", encoding="utf-8")
    for k, v in {"SENTINEL_INVENTORY_DIR": str(inv), "SENTINEL_SECRET_PROVIDER": "env", "SENTINEL_DIRECTORY": "fake",
                 "SENTINEL_ENVIRONMENT": "staging", "SENTINEL_DATABASE_URL": f"sqlite:///{tmp_path / 'x.db'}",
                 "SENTINEL_INGEST_VIP": "https://ingest.corp:4318"}.items():
        monkeypatch.setenv(k, v)
    out = tmp_path / "out"
    assert main(["agents", "render-k8s", "--app", "app1", "--out", str(out)]) == 0
    ds = yaml.safe_load((out / "k8s-emea-daemonset-values.yaml").read_text())
    cl = yaml.safe_load((out / "k8s-emea-cluster-values.yaml").read_text())
    assert ds["mode"] == "daemonset" and cl["mode"] == "deployment"
    assert main(["agents", "render-k8s", "--app", "nope", "--out", str(out)]) == 2
