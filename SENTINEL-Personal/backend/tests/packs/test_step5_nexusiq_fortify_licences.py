from datetime import datetime, timedelta, timezone

import httpx

from sentinel.inventory.models import AppEndpoints, AppFile, Component, LicenceEndpoint
from sentinel.packs.fortify.poller import FortifyPack
from sentinel.packs.nexusiq.poller import NexusIqPack


def test_nexusiq_primary_and_secondary_polling_and_version():
    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url.startswith("https://iq-primary.corp.local"):
            if "/ping" in url:
                return httpx.Response(200, text="pong")
            if "/healthcheck" in url:
                return httpx.Response(200, json={"db": {"healthy": True}, "disk": {"healthy": True}})
            if "/api/v2/product/version" in url:
                return httpx.Response(200, json={"version": "1.178.0"})
        if url.startswith("https://iq-secondary.corp.local"):
            if "/ping" in url:
                return httpx.Response(503, text="down")
        return httpx.Response(404)

    app = AppFile(
        app="nexusiq",
        name="Nexus IQ",
        owner_group="secops",
        snow_ci="CI-IQ",
        components=[
            Component(id="node-primary", kind="url", name="Primary", owner_group="secops", role="primary", instance="iq-1", hosts=["https://iq-primary.corp.local"]),
            Component(id="node-secondary", kind="url", name="Secondary", owner_group="secops", role="secondary", instance="iq-2", hosts=["https://iq-secondary.corp.local"]),
        ],
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        samples = NexusIqPack().poll(app, http, lambda _: "tok")
        ver = NexusIqPack().version(app, http, lambda _: "tok")

    node_ups = {(s.labels.get("node"), s.labels.get("role")): s.value for s in samples if s.name == "pack_up"}
    assert node_ups == {("iq-1", "primary"): 1.0, ("iq-2", "secondary"): 0.0}
    assert any(s.name == "nexusiq_node_up" and s.labels.get("node") == "iq-1" and s.value == 1.0 for s in samples)
    hc = {s.labels["check"]: s.value for s in samples if s.name == "nexusiq_healthcheck_ok"}
    assert hc == {"db": 1.0, "disk": 1.0}
    assert ver == {"nexusiq": "1.178.0"}


def test_fortify_sensors_last_seen_jobs_and_version():
    now = datetime.now(timezone.utc)
    seen_stale = (now - timedelta(minutes=25)).isoformat().replace("+00:00", "Z")
    seen_fresh = (now - timedelta(seconds=30)).isoformat().replace("+00:00", "Z")
    fail_recent = (now - timedelta(minutes=15)).isoformat().replace("+00:00", "Z")

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/ssc/api/v1/cloud/system/health":
            return httpx.Response(200, json={"status": "OK"})
        if req.url.path == "/ssc/api/v1/cloud/workers":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"name": "sensor-1", "state": "ACTIVE", "lastSeen": seen_fresh},
                        {"name": "sensor-2", "state": "OFFLINE", "lastSeen": seen_stale},
                    ]
                },
            )
        if req.url.path == "/ssc/api/v1/cloud/jobs":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"state": "PENDING"},
                        {"state": "RUNNING"},
                        {"state": "FAILED", "finishedAt": fail_recent},
                    ]
                },
            )
        if req.url.path == "/ssc/api/v1/cloud/system/version":
            return httpx.Response(200, json={"version": "24.2.0"})
        return httpx.Response(404)

    app = AppFile(
        app="fortify",
        name="Fortify SSC",
        owner_group="secops",
        snow_ci="CI-FORTIFY",
        components=[Component(id="url", kind="url", name="SSC", owner_group="secops", hosts=["https://ssc.corp.local"])],
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        samples = FortifyPack().poll(app, http, lambda _: "tok")
        ver = FortifyPack().version(app, http, lambda _: "tok")

    s_up = {s.labels["sensor"]: s.value for s in samples if s.name == "fortify_sensor_up"}
    assert s_up == {"sensor-1": 1.0, "sensor-2": 0.0}
    s_age = {s.labels["sensor"]: s.value for s in samples if s.name == "fortify_sensor_last_seen_seconds"}
    assert s_age["sensor-2"] >= 1400.0
    jobs = {s.labels["state"]: s.value for s in samples if s.name == "fortify_scan_jobs"}
    assert jobs == {"queued": 1.0, "running": 1.0, "failed_1h": 1.0}
    assert ver == {"fortify": "24.2.0"}


def test_manual_licence_endpoint_model():
    exp = datetime(2027, 6, 1, tzinfo=timezone.utc)
    app = AppFile(
        app="perfcenter",
        name="Performance Center",
        owner_group="qa",
        snow_ci="CI-PC",
        endpoints=AppEndpoints(licence=LicenceEndpoint(product="Performance Center", expires_at=exp)),
    )
    assert app.endpoints.licence is not None
    assert app.endpoints.licence.expires_at == exp
