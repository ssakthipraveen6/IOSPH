"""Nexus IQ active/passive behind one Avi pool: node_up for every node (also when down),
admin-port /healthcheck (200 and 500 bodies), and the Avi pool member enabled flag."""
from datetime import datetime, timezone

import httpx

from sentinel.collect.pollers.avi import AviController, poll_avi
from sentinel.inventory.models import AppFile, Component
from sentinel.packs.nexusiq.poller import NexusIqPack


def _app(**b_extra) -> AppFile:
    return AppFile(
        app="nexusiq", name="Nexus IQ", owner_group="secops", snow_ci="CI-IQ",
        components=[
            Component(id="node-a", kind="url", name="A", owner_group="secops", role="primary",
                      hosts=["https://iq-a.corp.local:8070"], labels={"avi_member": "iqa01"}),
            Component(id="node-b", kind="url", name="B", owner_group="secops", role="secondary",
                      hosts=["https://iq-b.corp.local:8070"], **b_extra),
            Component(id="stg", kind="url", name="STG", owner_group="secops", env="staging",
                      hosts=["https://iq-stg.corp.local"]),
        ],
    )


def test_down_node_still_gets_node_up_zero_with_member_and_staging_scope():
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(f"{req.url.host}:{req.url.port}{req.url.path}")
        if req.url.host == "iq-b.corp.local" and req.url.path == "/ping":
            return httpx.Response(200, text="pong")
        if req.url.host == "iq-b.corp.local" and req.url.path == "/healthcheck":
            return httpx.Response(200, json={"database": {"healthy": True}})
        raise httpx.ConnectError("refused", request=req)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        samples = NexusIqPack().poll(_app(admin_port=9071), http, lambda _: "")
    up = {s.labels["node"]: (s.value, s.labels["member"]) for s in samples if s.name == "nexusiq_node_up"}
    assert up == {"node-a": (0.0, "iqa01"), "node-b": (1.0, "iq-b.corp.local"), "stg": (0.0, "iq-stg.corp.local")}
    stg = next(s for s in samples if s.name == "nexusiq_node_up" and s.labels["node"] == "stg")
    assert stg.labels["sentinel_component"] == "nexusiq/stg"  # staging stays out of PROD views
    # admin_port from the component; healthcheck is not tried on a node whose /ping failed
    assert "iq-b.corp.local:9071/healthcheck" in seen
    assert not any(p.startswith("iq-a.corp.local") and p.endswith("/healthcheck") for p in seen)


def test_healthcheck_500_body_is_parsed_per_check_and_default_admin_port_is_8071():
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(f"{req.url.host}:{req.url.port}{req.url.path}")
        if req.url.path == "/ping":
            return httpx.Response(200, text="pong")
        if req.url.path == "/healthcheck":
            return httpx.Response(500, json={"deadlocks": {"healthy": True},
                                             "database": {"healthy": False, "message": "timeout"}})
        return httpx.Response(404)

    app = AppFile(app="nexusiq", name="IQ", owner_group="s", snow_ci="C", components=[
        Component(id="node-a", kind="url", name="A", owner_group="s", hosts=["https://iq-a.corp.local:8070"])])
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        samples = NexusIqPack().poll(app, http, lambda _: "")
    assert "iq-a.corp.local:8071/healthcheck" in seen
    hc = {s.labels["check"]: s.value for s in samples if s.name == "nexusiq_healthcheck_ok"}
    assert hc == {"deadlocks": 1.0, "database": 0.0}
    reach = [s.value for s in samples if s.name == "nexusiq_healthcheck_reachable"]
    assert reach == [1.0]
    assert all("timeout" not in v for s in samples for v in s.labels.values())


def test_healthcheck_admin_port_closed_is_reported_not_fatal():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/ping":
            return httpx.Response(200, text="pong")
        raise httpx.ConnectError("refused", request=req)

    app = AppFile(app="nexusiq", name="IQ", owner_group="s", snow_ci="C", components=[
        Component(id="node-a", kind="url", name="A", owner_group="s", hosts=["https://iq-a.corp.local"])])
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        samples = NexusIqPack().poll(app, http, lambda _: "")
    by = {s.name: s.value for s in samples}
    assert by["nexusiq_node_up"] == 1.0 and by["nexusiq_healthcheck_reachable"] == 0.0
    assert "nexusiq_healthcheck_ok" not in by


def test_avi_pool_member_enabled_defaults_true_and_reads_disabled():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/login":
            return httpx.Response(200, json={})
        if req.url.path == "/api/virtualservice-inventory":
            return httpx.Response(200, json={"results": [{"uuid": "vs-1", "config": {"name": "iq-vs"},
                                                          "runtime": {"oper_status": {"state": "OPER_UP"}},
                                                          "pools": ["pool-1"]}]})
        if req.url.path == "/api/pool-inventory/pool-1":
            return httpx.Response(200, json={"runtime": {"num_servers": 2, "num_servers_up": 1}})
        if req.url.path == "/api/pool/pool-1":
            return httpx.Response(200, json={"servers": [
                {"hostname": "iqa01", "ip": {"addr": "10.0.0.1"}},
                {"ip": {"addr": "10.0.0.2"}, "enabled": False}]})
        return httpx.Response(404)

    ctrl = AviController("https://avi.local", "ro", "pw", http=httpx.Client(transport=httpx.MockTransport(handler)))
    comp = Component(id="vip", kind="avi_vs", name="VIP", owner_group="net", hosts=["iq-vs"])
    samples = poll_avi(comp, ctrl, now=datetime(2026, 12, 20, tzinfo=timezone.utc))
    en = {s.labels["member"]: s.value for s in samples if s.name == "avi_pool_member_enabled"}
    assert en == {"iqa01": 1.0, "10.0.0.2": 0.0}
    # analytics/certificates 404 do not drop the pool samples
    assert any(s.name == "avi_pool_members_up" for s in samples)


def test_vip_url_is_polled_only_until_node_urls_are_filled():
    """role: vip (the load-balanced URL) is a node only while no node URL of its env is set."""
    seen: set[str] = set()

    def handler(req: httpx.Request) -> httpx.Response:
        seen.add(req.url.host)
        return httpx.Response(200, text="pong")

    vip = Component(id="url", kind="url", name="VIP", owner_group="secops", role="vip",
                    hosts=["https://iq.corp.local"])
    node = Component(id="node-1", kind="url", name="N1", owner_group="secops", role="primary",
                     hosts=["https://iq-n1.corp.local:8070"])
    unfilled = Component(id="node-2", kind="url", name="N2", owner_group="secops", role="secondary",
                         hosts=["FILL-https://iq-n2"])
    stg = Component(id="stg-url", kind="url", name="STG", owner_group="secops", env="staging",
                    hosts=["https://iq-stg.corp.local"])

    def run(comps):
        seen.clear()
        app = AppFile(app="nexusiq", name="Nexus IQ", owner_group="secops", snow_ci="CI-IQ", components=comps)
        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            NexusIqPack().poll(app, http, lambda _: "")
        return set(seen)

    # node URLs still FILL: the VIP is polled (staging URL does not count for prod)
    assert run([vip, unfilled, stg]) == {"iq.corp.local", "iq-stg.corp.local"}
    # a node URL is filled: the VIP is no longer polled as a node
    assert run([vip, node, unfilled, stg]) == {"iq-n1.corp.local", "iq-stg.corp.local"}
