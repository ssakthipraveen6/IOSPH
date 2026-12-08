import json
from pathlib import Path

from sentinel_probe.__main__ import upload_connections
from sentinel_probe.checks.connections import aggregate, parse_proc_net, parse_windows_json
from sentinel_probe.checks.tcp import count_windows_states
from sentinel_probe.config import ProbeConfig

# 10.0.0.5:8080 listens; 10.0.0.9 connected to it twice; we connect out to 10.0.0.20:5432; ssh is ignored.
PROC = """  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode
   0: 0500000A:1F90 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 1
   1: 0500000A:1F90 0900000A:C350 01 00000000:00000000 00:00000000 00000000     0        0 2
   2: 0500000A:1F90 0900000A:C351 01 00000000:00000000 00:00000000 00000000     0        0 3
   3: 0500000A:D431 1400000A:1538 01 00000000:00000000 00:00000000 00000000     0        0 4
   4: 0500000A:0016 0900000A:C352 01 00000000:00000000 00:00000000 00000000     0        0 5
   5: 0100007F:1F90 0100007F:C353 01 00000000:00000000 00:00000000 00000000     0        0 6
"""


def test_linux_rows_are_grouped_by_peer_and_service_port(tmp_path: Path):
    f = tmp_path / "tcp"
    f.write_text(PROC)
    est, listen = parse_proc_net([f])
    assert 8080 in listen and 22 not in listen
    rows = aggregate(est, listen | {22})
    assert {"peer": "10.0.0.9", "port": 8080, "direction": "server", "count": 2} in rows
    assert {"peer": "10.0.0.20", "port": 5432, "direction": "client", "count": 1} in rows
    assert all(r["port"] != 22 and r["peer"] != "127.0.0.1" for r in rows)


def test_windows_json_numeric_and_named_states():
    rows = [
        {"LocalAddress": "10.0.0.5", "LocalPort": 443, "RemoteAddress": "0.0.0.0", "RemotePort": 0, "State": 2},
        {"LocalAddress": "10.0.0.5", "LocalPort": 443, "RemoteAddress": "10.0.0.7", "RemotePort": 50000, "State": 5},
        {"LocalAddress": "10.0.0.5", "LocalPort": 51000, "RemoteAddress": "10.0.0.8", "RemotePort": 1433, "State": "Established"},
    ]
    est, listen = parse_windows_json(json.dumps(rows))
    out = aggregate(est, listen)
    assert {"peer": "10.0.0.7", "port": 443, "direction": "server", "count": 1} in out
    assert {"peer": "10.0.0.8", "port": 1433, "direction": "client", "count": 1} in out
    assert parse_windows_json(json.dumps(rows[0]))[1] == {443}
    assert {p["labels"]["state"] for p in count_windows_states(json.dumps(rows))} == {"LISTEN", "ESTABLISHED"}


def test_upload_posts_with_token_only_when_configured():
    sent = []
    cfg = ProbeConfig(host="h1", app="jenkins", component="jenkins/controller-1", connections_url="https://s/api/ingest/connections", state_file="")
    ok = upload_connections(cfg, token_fn=lambda c: "tok", post=lambda url, body, headers, timeout: sent.append((url, body, headers)),
                            collect=lambda ports, ips: [{"peer": "10.0.0.8", "port": 1433, "direction": "client", "count": 3}])
    assert ok and sent[0][1]["host"] == "h1" and sent[0][2]["Authorization"] == "Bearer tok"
    assert not upload_connections(ProbeConfig(host="h", app="a", component="a/b"), token_fn=lambda c: "t")
