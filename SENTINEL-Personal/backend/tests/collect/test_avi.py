from datetime import datetime, timezone
import httpx
import pytest

from sentinel.collect.pollers.avi import AviController, poll_avi
from sentinel.collect.writer import MetricWriter
from sentinel.inventory.models import Component
from sentinel.stores.metrics import Sample


def by_name(samples: list[Sample]) -> dict[str, Sample]:
    return {s.name: s for s in samples}


def test_avi_reads_inventory_pages_pools_metrics_and_certificates():
    """Shapes as documented by the Avi API (VsInventory, PoolInventory, MetricsQueryResponse, SSLKeyAndCertificate)."""
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.path + ("?" + req.url.query.decode() if req.url.query else ""))
        if req.url.path == "/login":
            return httpx.Response(200, json={})
        if req.url.path == "/api/virtualservice-inventory":
            if req.url.params.get("page") == "2":
                return httpx.Response(200, json={"count": 2, "results": [{
                    "uuid": "virtualservice-1", "config": {"name": "jenkins-vip", "uuid": "virtualservice-1"},
                    "runtime": {"oper_status": {"state": "OPER_UP"}}, "health_score": {"health_score": 87.0},
                    "pools": ["pool-1"],
                }]})
            assert req.url.params["page_size"] == "200"
            return httpx.Response(200, json={"count": 2, "next": "https://avi.local/api/virtualservice-inventory?page=2&page_size=200",
                                             "results": [{"uuid": "virtualservice-9", "config": {"name": "other"}}]})
        if req.url.path == "/api/pool-inventory/pool-1":
            return httpx.Response(200, json={"uuid": "pool-1", "runtime": {"num_servers": 3, "num_servers_up": 2}})
        if req.url.path == "/api/analytics/metrics/virtualservice/virtualservice-1":
            assert "l7_client.avg_client_txn_latency" in req.url.params["metric_id"]
            return httpx.Response(200, json={"series": [
                {"header": {"name": "l7_client.avg_client_txn_latency", "units": "MILLISECONDS"},
                 "data": [{"timestamp": "2026-11-29T00:00:00+00:00", "value": 12.5}]},
                {"header": {"name": "l7_client.avg_error_responses"}, "data": [{"timestamp": "t", "value": 0.4}]},
                {"header": {"name": "l7_client.pct_response_errors"}, "data": [{"timestamp": "t", "is_null": True}]},
            ]})
        if req.url.path == "/api/virtualservice/virtualservice-1":
            return httpx.Response(200, json={"ssl_key_and_certificate_refs": [
                "https://avi.local/api/sslkeyandcertificate/sslkeyandcertificate-1#jenkins-cert"]})
        if req.url.path == "/api/sslkeyandcertificate/sslkeyandcertificate-1":
            return httpx.Response(200, json={"name": "jenkins-cert", "certificate": {
                "not_after": "2026-12-29 00:00:00", "fingerprint": "SHA1 Fingerprint=AB:CD", "signature_algorithm": "sha256WithRSAEncryption",
                "subject": {"common_name": "jenkins.corp"}}})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    ctrl = AviController("https://avi.local", "ro", "pw", http=http)
    comp = Component(id="vip", kind="avi_vs", name="VIP", owner_group="net", hosts=["jenkins-vip"])
    s = by_name(poll_avi(comp, ctrl, now=datetime(2026, 11, 29, tzinfo=timezone.utc)))
    assert s["avi_vs_up"].value == 1.0 and s["avi_vs_up"].labels["vs"] == "jenkins-vip"
    assert s["avi_vs_health_score"].value == 87.0
    assert s["avi_pool_members_up"].value == 2.0
    assert s["avi_pool_members_total"].value == 3.0
    assert s["avi_vs_response_ms"].value == 12.5
    assert s["avi_vs_errors_per_s"].value == 0.4
    assert "avi_vs_error_pct" not in s  # null point: no sample rather than a fake 0
    cert = s["avi_cert_days_left"]
    assert cert.value == 30.0 and cert.labels["cert"] == "jenkins.corp" and cert.labels["fingerprint"] == "SHA1 Fingerprint=AB:CD"
    # The second component of the same poll reuses the virtual service list.
    poll_avi(comp, ctrl, now=datetime(2026, 11, 29, tzinfo=timezone.utc))
    assert sum(1 for x in seen if x.startswith("/api/virtualservice-inventory")) == 2


def test_avi_state_still_reported_when_analytics_and_certificates_are_refused():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/login":
            return httpx.Response(200, json={})
        if req.url.path == "/api/virtualservice-inventory":
            return httpx.Response(200, json={"results": [{"uuid": "vs-1", "config": {"name": "jenkins-vip"},
                                                          "runtime": {"oper_status": {"state": "OPER_DOWN"}}}]})
        return httpx.Response(403)

    ctrl = AviController("https://avi.local", "ro", "pw", http=httpx.Client(transport=httpx.MockTransport(handler)))
    comp = Component(id="vip", kind="avi_vs", name="VIP", owner_group="net", hosts=["jenkins-vip"])
    s = by_name(poll_avi(comp, ctrl, now=datetime(2026, 11, 29, tzinfo=timezone.utc)))
    assert s["avi_vs_up"].value == 0.0 and s["avi_pool_members_total"].value == 0.0
    assert "avi_vs_response_ms" not in s and "avi_cert_days_left" not in s


def test_writer_continues_when_one_node_fails():
    seen_nodes = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_nodes.append(str(req.url))
        if "vm1" in str(req.url):
            return httpx.Response(503)
        return httpx.Response(204)

    writer = MetricWriter(
        ["http://vm1:8428", "http://vm2:8428"],
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    writer.write([Sample(labels={"app": "jenkins"}, value=1.0, at=datetime(2026, 11, 29, tzinfo=timezone.utc), name="up")])
    assert len(seen_nodes) == 2
    assert writer.errors_total == 1


def test_avi_relogin_on_401_and_breaker():
    from sentinel.collect.pollers.registry import BreakerRegistry

    logins = 0
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal logins, calls
        if req.url.path == "/login":
            logins += 1
            return httpx.Response(200, json={"ok": True})
        if req.url.path == "/api/virtualservice-inventory":
            calls += 1
            if calls == 1:
                return httpx.Response(401)
            return httpx.Response(200, json={"results": []})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    ctrl = AviController("https://avi.local", "ro", "pw", http=http)
    comp = Component(id="vip", kind="avi_vs", name="VIP", owner_group="net", hosts=["jenkins-vip"])
    samples = poll_avi(comp, ctrl, now=datetime(2026, 11, 29, tzinfo=timezone.utc), breakers=BreakerRegistry())
    assert logins == 2
    assert samples == []


def test_capture_avi_saves_answers_without_private_keys(tmp_path):
    import json

    from sentinel.collect.pollers.avi import capture_avi

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/login":
            return httpx.Response(200, json={})
        if req.url.path == "/api/virtualservice-inventory":
            return httpx.Response(200, json={"results": [{"uuid": "vs-1", "config": {"name": "jenkins-vip"}, "pools": ["pool-1"]}]})
        if req.url.path == "/api/virtualservice/vs-1":
            return httpx.Response(200, json={"ssl_key_and_certificate_refs": ["https://a/api/sslkeyandcertificate/cert-1"]})
        if req.url.path == "/api/sslkeyandcertificate/cert-1":
            return httpx.Response(200, json={"name": "c", "key": "-----BEGIN PRIVATE KEY-----", "certificate": {"not_after": "x"}})
        return httpx.Response(200, json={"ok": True})

    files = capture_avi("https://a", "u", "p", httpx.Client(transport=httpx.MockTransport(handler)), tmp_path, "jenkins-vip")
    names = sorted(f.name for f in files)
    assert "sslkeyandcertificate-cert-1.json" in names and "pool-inventory-pool-1.json" in names
    cert = json.loads((tmp_path / "sslkeyandcertificate-cert-1.json").read_text())
    assert cert["key"] == "<removed>" and "PRIVATE" not in (tmp_path / "sslkeyandcertificate-cert-1.json").read_text()


def test_avi_emits_pool_member_up_from_pool_inventory_without_extra_requests():
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.path)
        if req.url.path == "/login":
            return httpx.Response(200, json={})
        if req.url.path == "/api/virtualservice-inventory":
            return httpx.Response(200, json={"results": [{
                "uuid": "vs-1",
                "config": {"name": "jenkins-vip"},
                "runtime": {"oper_status": {"state": "OPER_UP"}},
                "pools": ["pool-1"],
            }]})
        if req.url.path == "/api/pool-inventory/pool-1":
            return httpx.Response(200, json={
                "uuid": "pool-1",
                "config": {"name": "jenkins-pool"},
                "runtime": {
                    "num_servers": 4,
                    "num_servers_up": 2,
                    "members": [
                        {"hostname": "j1.corp", "enabled": True, "oper_status": {"state": "OPER_UP"}},
                        {"ip": {"addr": "10.0.0.2"}, "status": "ENABLED-UP"},
                        {"hostname": "j3.corp", "enabled": False, "oper_status": {"state": "OPER_UP"}},
                        {"hostname": "j4.corp", "enabled": True, "oper_status": {"state": "OPER_DOWN"}},
                    ],
                },
            })
        return httpx.Response(404)

    ctrl = AviController("https://avi.local", "ro", "pw", http=httpx.Client(transport=httpx.MockTransport(handler)))
    comp = Component(id="vip", kind="avi_vs", name="VIP", owner_group="net", hosts=["jenkins-vip"])
    samples = poll_avi(comp, ctrl, now=datetime(2026, 11, 29, tzinfo=timezone.utc))

    member_up = {(s.labels["pool"], s.labels["member"]): s.value for s in samples if s.name == "avi_pool_member_up"}
    assert member_up == {
        ("jenkins-pool", "j1.corp"): 1.0,
        ("jenkins-pool", "10.0.0.2"): 1.0,
        ("jenkins-pool", "j3.corp"): 0.0,
        ("jenkins-pool", "j4.corp"): 0.0,
    }
    assert seen.count("/api/pool-inventory/pool-1") == 1
    assert seen.count("/api/pool/pool-1") == 1
    assert all(p != "/api/pool/pool-1/runtime" for p in seen)
