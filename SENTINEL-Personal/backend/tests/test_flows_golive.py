"""`sentinel ports` lists every flow the firewall team must open (go-live fixes, step 5).

Before: apps switched off in YAML were still listed, the gateway's database receivers,
the worker's PostgreSQL query stats, the directory checks, the host agents' CyberArk
call, NTP and the Jenkins fix trigger were missing, ClickHouse replicas had no flow to
each other and the Keeper flow named the Raft port (9234) instead of the client port.
"""
import re
import shutil
from pathlib import Path

import yaml

from sentinel.collect.gateway_config import render_gateway_config
from sentinel.config import Settings
from sentinel.flows import all_flows
from sentinel.inventory.loader import Inventory, InventoryStore

ROOT = Path(__file__).parents[2]
EMPTY = Inventory(apps={}, components={}, shared={})


def _inventory(tmp_path: Path, edit=None) -> Inventory:
    inv = tmp_path / "inventory"
    shutil.copytree(ROOT / "fixtures" / "inventory-example", inv)
    if edit is not None:
        edit(inv)
    store = InventoryStore(inv)
    assert store.reload().errors == []
    return store.current


def _replace(inv: Path, rel: str, old: str, new: str) -> None:
    p = inv / rel
    text = p.read_text(encoding="utf-8")
    assert old in text
    p.write_text(text.replace(old, new, 1), encoding="utf-8")


def _settings(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def test_switched_off_app_has_no_flows(tmp_path):
    inv = _inventory(tmp_path, lambda d: _replace(d, "apps/aquasec.yaml", "\nenabled: true\n", "\nenabled: false\n"))
    flows = all_flows(_settings(), inv)
    assert not [f for f in flows if "aquasec" in f.name or "aquasec" in f.dest_host]
    assert [f for f in flows if f.dest_host == "sonarqube.example.internal"]


def test_switched_off_component_has_no_flow(tmp_path):
    inv = _inventory(tmp_path, lambda d: _replace(d, "apps/sonarqube.yaml", "  - id: stg-url\n",
                                                  "  - id: stg-url\n    enabled: false\n"))
    hosts = {f.dest_host for f in all_flows(_settings(), inv)}
    assert "sonarqube-stg.example.internal" not in hosts
    assert "sonarqube.example.internal" in hosts


def test_gateway_reaches_every_database_it_reads(tmp_path):
    inv = _inventory(tmp_path)
    settings = _settings()
    receivers = yaml.safe_load(render_gateway_config(inv, settings))["receivers"]
    targets = set()
    for name, cfg in receivers.items():
        kind = name.split("/")[0]
        if kind in ("postgresql", "oracledb"):
            host, port = cfg["endpoint"].rsplit(":", 1)
            targets.add((host, int(port)))
        elif kind == "sqlserver":
            targets.add((cfg["server"], int(cfg["port"])))
    assert len(targets) > 3
    gateway = {(f.dest_host, f.dest_port) for f in all_flows(settings, inv) if f.source == "Gateway"}
    assert targets <= gateway


def test_worker_reaches_postgresql_databases_for_query_stats(tmp_path):
    inv = _inventory(tmp_path)
    worker = {(f.dest_host, f.dest_port) for f in all_flows(_settings(), inv) if f.source == "Worker"}
    pg = [c for cid, c in inv.components.items()
          if c.kind == "database" and c.engine == "postgresql" and c.enabled and c.hosts]
    assert pg
    for c in pg:
        assert (c.hosts[0], c.port or 5432) in worker


def test_worker_reaches_the_shared_directory_checks(tmp_path):
    inv = _inventory(tmp_path)
    worker = {(f.dest_host, f.dest_port) for f in all_flows(_settings(), inv) if f.source == "Worker"}
    assert ("ldap.corp.example.internal", 636) in worker
    assert ("sso.corp.example.internal", 443) in worker


def test_worker_reaches_the_kubernetes_api_for_volume_discovery(tmp_path):
    k8s = ("  - id: k8s\n    kind: k8s_cluster\n    name: Build cluster\n    owner_group: devops\n"
           "    api_url: https://k8s-api.bank.local:6443\n    secret: sonarqube-k8s-token\n")
    inv = _inventory(tmp_path, lambda d: _replace(d, "apps/sonarqube.yaml", "components:\n", "components:\n" + k8s))
    worker = {(f.dest_host, f.dest_port) for f in all_flows(_settings(), inv) if f.source == "Worker"}
    assert ("k8s-api.bank.local", 6443) in worker


def test_clickhouse_replicas_and_keeper_use_the_ports_in_the_server_config():
    tmpl = (ROOT / "infra/pre-req/03-clickhouse-rhel/config.d/cluster.xml.tmpl").read_text(encoding="utf-8")
    keeper_port = int(re.search(r"<zookeeper>.*?<port>(\d+)</port>", tmpl, re.S).group(1))
    s = _settings(clickhouse_nodes=["https://ch1.bank.local:8443", "https://ch2.bank.local:8443"])
    flows = all_flows(s, EMPTY)
    pairs = {(f.source, f.dest_host, f.dest_port) for f in flows}
    assert ("ch1.bank.local", "ch2.bank.local", 9009) in pairs
    assert ("ch2.bank.local", "ch1.bank.local", 9009) in pairs
    keeper = [f for f in flows if f.dest_host == "clickhouse-keeper"]
    assert {f.source for f in keeper} == {"ch1.bank.local", "ch2.bank.local"}
    assert {f.dest_port for f in keeper} == {keeper_port}


def test_host_agents_reach_cyberark_for_their_ingest_token():
    s = _settings(ccp_url="https://ccp.bank.local", agent_ccp_app_id="SENTINEL-AGENT")
    assert [f for f in all_flows(s, EMPTY)
            if f.source == "Host agents" and f.dest_host == "ccp.bank.local" and f.dest_port == 443]


def test_ports_and_optional_flows_come_from_settings():
    s = _settings(smtp_host="smtp.bank.local", smtp_port=587, avi_syslog_port=6514,
                  ntp_server="ntp.bank.local", jenkins_url="https://jenkins-fix.bank.local")
    flows = all_flows(s, EMPTY)
    by_host = {f.dest_host: f for f in flows}
    assert by_host["smtp.bank.local"].dest_port == 587
    assert [f for f in flows if f.source == "Avi SE"][0].dest_port == 6514
    assert (by_host["ntp.bank.local"].dest_port, by_host["ntp.bank.local"].protocol) == (123, "udp")
    assert (by_host["jenkins-fix.bank.local"].source, by_host["jenkins-fix.bank.local"].dest_port) == ("API", 443)


def test_host_probes_reach_the_sentinel_url_for_uploads():
    # probe.json sends the package list (SBOM) and connections to SENTINEL_PUBLIC_URL.
    s = _settings(public_url="https://sentinel.bank.local")
    assert [f for f in all_flows(s, EMPTY)
            if f.source == "Host probes" and f.dest_host == "sentinel.bank.local" and f.dest_port == 443]
