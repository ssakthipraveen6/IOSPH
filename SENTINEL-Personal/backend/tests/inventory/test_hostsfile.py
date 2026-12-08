"""Per-app Ansible-style hosts files: inventory/hosts/<app>.ini."""
import pytest
import yaml

from sentinel.inventory.hostsfile import HostsFileError, parse_hosts_ini
from sentinel.inventory.loader import InventoryStore

INI = """
# comment
[windows]
win-01
win-02 os=windows ansible_host=10.0.0.2

[linux]
lnx-[01:03]
db-[a:b] ; trailing comment

[web]
win-0[1:2]

[workers]
lnx-[01:03]

[all:children]
web
workers

[all:vars]
ansible_user=svc
"""


def test_parse_groups_ranges_children_and_os():
    hf = parse_hosts_ini(INI)
    assert hf.hosts_of("linux") == ["lnx-01", "lnx-02", "lnx-03", "db-a", "db-b"]
    assert hf.hosts_of("web") == ["win-01", "win-02"]
    assert hf.hosts_of("all") == ["win-01", "win-02", "lnx-01", "lnx-02", "lnx-03"]
    assert hf.os_of("win-02") == "windows" and hf.os_of("lnx-02") == "linux"
    assert hf.host_vars["win-02"]["ansible_host"] == "10.0.0.2"


@pytest.mark.parametrize(
    "text, msg",
    [
        ("[a:children]\nb\n", "b"),
        ("[a:children]\nb\n[b:children]\na\n", "itself"),
        ("[windows]\nh1\n[linux]\nh1\n", "h1"),
        ("[g\nh1\n", "line 1"),
    ],
)
def test_parse_errors(text, msg):
    with pytest.raises(HostsFileError) as e:
        parse_hosts_ini(text)
    assert msg in str(e.value)


def _write(tmp_path, components, node_groups=None, ini=None):
    (tmp_path / "apps").mkdir(exist_ok=True)
    data = {"app": "app1", "name": "App1", "owner_group": "devops", "snow_ci": "CI-APP1",
            "components": components, "node_groups": node_groups or []}
    (tmp_path / "apps/app1.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    if ini is not None:
        (tmp_path / "hosts").mkdir(exist_ok=True)
        (tmp_path / "hosts/app1.ini").write_text(ini, encoding="utf-8")


def _server(cid, **kw):
    return {"id": cid, "kind": "server", "name": cid, "owner_group": "devops", **kw}


def test_loader_fills_hosts_and_os(tmp_path):
    _write(
        tmp_path,
        [_server("web", hosts_from="web"), _server("workers"), _server("extra", hosts=["x-01"], hosts_from=["web"])],
        node_groups=[{"id": "pool", "name": "Pool", "role": "build_agent", "discovery": "hosts", "hosts_from": ["workers"]}],
        ini=INI,
    )
    store = InventoryStore(tmp_path)
    assert store.reload().errors == []
    inv = store.current
    assert inv.components["app1/web"].hosts == ["win-01", "win-02"]
    assert inv.components["app1/workers"].hosts == ["lnx-01", "lnx-02", "lnx-03"]  # matched by name
    assert inv.components["app1/extra"].hosts == ["x-01", "win-01", "win-02"]
    pool = inv.apps["app1"].node_groups[0]
    assert pool.hosts == ["lnx-01", "lnx-02", "lnx-03"] and pool.os == "linux"
    assert inv.host_os["win-01"] == "windows" and inv.host_os["db-a"] == "linux"


def test_unknown_group_rejects_app(tmp_path):
    _write(tmp_path, [_server("web", hosts_from="nope")], ini=INI)
    res = InventoryStore(tmp_path).reload()
    assert any("nope" in e.message for e in res.errors)


def test_hosts_from_without_file_is_an_error(tmp_path):
    _write(tmp_path, [_server("web", hosts_from="web")])
    res = InventoryStore(tmp_path).reload()
    assert any("hosts/app1.ini" in e.message for e in res.errors)


def test_bad_file_keeps_last_good(tmp_path):
    _write(tmp_path, [_server("web", hosts_from="web")], ini=INI)
    store = InventoryStore(tmp_path)
    store.reload()
    (tmp_path / "hosts/app1.ini").write_text("[web\n", encoding="utf-8")
    res = store.reload()
    assert any(e.file.endswith("app1.ini") for e in res.errors)
    assert store.current.components["app1/web"].hosts == ["win-01", "win-02"]


def test_example_jenkins_hosts(example_inventory):
    inv = example_inventory
    assert inv.components["jenkins/controller-1"].hosts == ["jnk-ctl-01"]
    jump = next(g for g in inv.apps["jenkins"].node_groups if g.id == "jump")
    assert jump.os == "linux" and len(jump.hosts) == 2
    assert inv.host_os["jnk-ctl-01"] == "windows"


def test_every_example_app_has_a_hosts_file_and_loads():
    from pathlib import Path

    root = Path(__file__).parents[3] / "fixtures/inventory-example"
    apps = sorted(p.stem for p in (root / "apps").glob("*.yaml") if not p.name.startswith("_"))
    assert apps and all((root / "hosts" / f"{a}.ini").is_file() for a in apps)
    store = InventoryStore(root)
    assert store.reload().errors == []
    inv = store.current
    # every server-backed node group got its servers and an OS
    for a in apps:
        for g in inv.apps[a].node_groups:
            if g.discovery == "hosts":
                assert g.hosts and g.os, f"{a}/{g.id}"
                assert len(g.hosts) == g.expected_count, f"{a}/{g.id}"
    assert inv.host_os["tc-agent-100.example.internal"] == "windows"


def test_agent_config_for_node_group_host(example_inventory):
    from sentinel.collect.agent_config import render_agent_config
    from sentinel.config import Settings

    cfg = render_agent_config("jnk-jump-01.example.internal", example_inventory, Settings(), os_family="linux")
    assert "jenkins/jump" in cfg


def test_setup_check_lists_placeholder_servers():
    from pathlib import Path

    from sentinel.setup_check import _inventory_gaps

    store = InventoryStore(Path(__file__).parents[3] / "fixtures/inventory-example")
    store.reload()
    gaps = [g for g in _inventory_gaps(store.current, []) if g.where == "hosts/teamcity.ini"]
    assert any("agents" in g.what and "100 placeholder" in g.what for g in gaps)
