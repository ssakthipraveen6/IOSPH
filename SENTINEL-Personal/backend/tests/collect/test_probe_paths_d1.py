"""Final plan D1/D3: network paths and required services reach probe.json; rules exist."""
import json
from pathlib import Path
import socket
import sys
import threading

from sentinel.collect.agent_config import render_probe_config
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.jobs.registry import probe_alert_rules

APP = """schema: 2
app: payapi
name: Pay API
owner_group: platform
snow_ci: CI-PAY
enabled: true
components:
  - id: url
    kind: url
    name: Pay API URL
    owner_group: platform
    hosts: ["https://pay.corp.test:8443"]
  - id: db
    kind: database
    name: Pay DB
    owner_group: dba
    hosts: ["paydb.corp.test"]
  - id: todo
    kind: url
    name: Not filled
    owner_group: platform
    hosts: ["FILL-https://later"]
node_groups:
  - id: app
    name: App servers
    role: app
    hosts: [pay-04, pay-01, pay-03, pay-02]
    probe:
      services: [PayService, FILL-service, W3SVC]
"""


def _store(tmp_path: Path, connectivity: str | None = None) -> InventoryStore:
    (tmp_path / "apps").mkdir()
    (tmp_path / "apps" / "payapi.yaml").write_text(APP, encoding="utf-8")
    if connectivity is not None:
        (tmp_path / "connectivity.yaml").write_text(connectivity, encoding="utf-8")
    store = InventoryStore(tmp_path)
    assert store.reload().errors == []
    return store


def _probe(store: InventoryStore, tmp_path: Path, host: str) -> dict:
    return json.loads(render_probe_config(host, store.current, Settings(_env_file=None, environment="staging", inventory_dir=tmp_path)))


def test_paths_go_to_the_first_three_hosts_of_the_group(tmp_path):
    store = _store(tmp_path)
    first = _probe(store, tmp_path, "pay-01")
    targets = {(p["host"], p["port"], p["expect"]) for p in first["paths"]}
    assert targets == {("pay.corp.test", 8443, "open"), ("paydb.corp.test", 5432, "open")}
    assert all(p["id"].startswith("auto:payapi/app->") for p in first["paths"])
    assert _probe(store, tmp_path, "pay-03")["paths"]  # sorted: pay-01, pay-02, pay-03
    assert _probe(store, tmp_path, "pay-04")["paths"] == []  # 4th host: no path checks


def test_required_services_skip_fill_values(tmp_path):
    store = _store(tmp_path)
    assert _probe(store, tmp_path, "pay-02")["services"] == ["PayService", "W3SVC"]


def test_connectivity_yaml_adds_blocked_and_disables(tmp_path):
    store = _store(tmp_path, """
paths:
  - id: "auto:payapi/app->payapi/db:5432"
    disable: true
  - id: no-internet
    from: payapi/app
    to: "8.8.8.8:53"
    expect: blocked
""")
    paths = {p["id"]: p for p in _probe(store, tmp_path, "pay-01")["paths"]}
    assert "auto:payapi/app->payapi/db:5432" not in paths
    assert paths["no-internet"] == {"id": "no-internet", "host": "8.8.8.8", "port": 53, "expect": "blocked"}


def test_broken_connectivity_yaml_does_not_break_agent_config(tmp_path):
    store = _store(tmp_path, "paths: [this is: not: valid")
    assert _probe(store, tmp_path, "pay-01")["paths"]  # derived paths still there


def test_probe_rules():
    rules = {r.id: r for r in probe_alert_rules()}
    assert rules["probe-path-down"].severity == "critical" and 'expect!="blocked"' in rules["probe-path-down"].query
    assert rules["probe-path-should-be-blocked"].query == 'probe_path_up{expect="blocked"}'
    assert rules["probe-service-down"].query == "probe_service_up"


def test_probe_reports_expect_label_and_real_tcp(tmp_path):
    """The probe's path check against a real local listener, through run_once's metric labels."""
    sys.path.insert(0, str(Path(__file__).parents[3] / "probe"))
    from sentinel_probe import __main__ as probe_main
    from sentinel_probe.config import ProbeConfig

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]
    threading.Thread(target=lambda: [srv.accept() for _ in range(3)], daemon=True).start()
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    closed_port = closed.getsockname()[1]
    closed.close()

    sent: list = []
    cfg = ProbeConfig(host="pay-01", app="payapi", component="payapi/app", paths=[
        {"id": "open-ok", "host": "127.0.0.1", "port": port, "expect": "open"},
        {"id": "blocked-ok", "host": "127.0.0.1", "port": closed_port, "expect": "blocked"},
        {"id": "blocked-but-open", "host": "127.0.0.1", "port": port, "expect": "blocked"},
    ])
    import pytest

    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(probe_main, "post_json", lambda url, payload, *a, **k: sent.append(payload))
        mp.setattr(probe_main, "ingest_token", lambda *a, **k: "t", raising=False)
        probe_main.run_once(cfg)
    finally:
        mp.undo()
        srv.close()
    text = json.dumps(sent)
    assert '"expect"' in text
    ups = {}
    for payload in sent:
        for rm in payload.get("resourceMetrics", []):
            for sm in rm.get("scopeMetrics", []):
                for m in sm.get("metrics", []):
                    if m.get("name") != "probe_path_up":
                        continue
                    for dp in m["gauge"]["dataPoints"]:
                        attrs = {a["key"]: a["value"].get("stringValue") for a in dp["attributes"]}
                        ups[attrs["path"]] = (dp.get("asDouble"), attrs["expect"])
    assert ups["open-ok"] == (1.0, "open")
    assert ups["blocked-ok"] == (1.0, "blocked")
    assert ups["blocked-but-open"] == (0.0, "blocked")
