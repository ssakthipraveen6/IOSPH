from datetime import datetime, timedelta, timezone

import httpx

from sentinel.inventory.models import AppFile, Component, NodeGroup
from sentinel.packs.artifactory.poller import ArtifactoryPack
from sentinel.packs.bitbucket.poller import BitbucketPack


def test_artifactory_s3_skips_used_pct_and_group_members_per_region_and_xray():
    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url.startswith("https://art-emea.corp.local"):
            if "/storageinfo" in url:
                return httpx.Response(
                    200,
                    json={
                        "fileStoreSummary": {"storageType": "s3-storage-v3", "usedSpace": "120 TB"},
                        "binariesSummary": {"binariesCount": "1,234,567"},
                    },
                )
            if "/nodes" in url:
                return httpx.Response(200, json={"nodes": [{"node_id": "emea-app-1", "state": "RUNNING"}]})
            if "/replications" in url:
                return httpx.Response(200, json=[])
        if url.startswith("https://art-apac.corp.local"):
            if "/storageinfo" in url:
                return httpx.Response(
                    200,
                    json={
                        "fileStoreSummary": {"storageType": "filesystem", "usedSpace": "10 TB (55.0%)"},
                        "binariesSummary": {"binariesCount": "100"},
                    },
                )
            if "/nodes" in url:
                return httpx.Response(200, json={"nodes": [{"node_id": "apac-app-1", "state": "RUNNING"}]})
            if "/replications" in url:
                return httpx.Response(200, json=[])
        if url.startswith("https://xray-apac.corp.local"):
            if "/xray/api/v1/system/ping" in url:
                return httpx.Response(200, json={"status": "pong"})
        return httpx.Response(404)

    app = AppFile(
        app="artifactory",
        name="Artifactory",
        owner_group="devops",
        snow_ci="CI-ART",
        components=[
            Component(id="emea-url", kind="url", name="EMEA", owner_group="devops", region="emea", instance="emea", hosts=["https://art-emea.corp.local"]),
            Component(id="apac-url", kind="url", name="APAC", owner_group="devops", region="apac", instance="apac", hosts=["https://art-apac.corp.local"]),
            Component(id="xray-apac-url", kind="url", name="Xray APAC", owner_group="devops", region="apac", role="xray", instance="xray-apac", hosts=["https://xray-apac.corp.local"]),
        ],
        node_groups=[
            NodeGroup(id="app-apac", name="APAC App", role="app", region="apac", expected_count=2),
            NodeGroup(id="xray-apac", name="APAC Xray", role="xray", region="apac", expected_count=2),
        ],
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        samples = ArtifactoryPack().poll(app, http, lambda _: "tok")
        apac_nodes = ArtifactoryPack().group_members(app, app.node_groups[0], http, lambda _: "tok")
        xray_nodes = ArtifactoryPack().group_members(app, app.node_groups[1], http, lambda _: "tok")

    # S3 storage skips artifactory_storage_used_pct for EMEA
    emea_pct = [s for s in samples if s.name == "artifactory_storage_used_pct" and s.labels.get("region") == "emea"]
    assert emea_pct == []
    apac_pct = [s for s in samples if s.name == "artifactory_storage_used_pct" and s.labels.get("region") == "apac"]
    assert len(apac_pct) == 1 and apac_pct[0].value == 55.0

    # Binary store info + count present
    assert any(s.name == "artifactory_binarystore_type" and s.labels.get("storage_type") == "s3-storage-v3" for s in samples)
    emea_cnt = [s for s in samples if s.name == "artifactory_binaries_count" and s.labels.get("region") == "emea"]
    assert emea_cnt and emea_cnt[0].value == 1234567.0

    # Xray polled separately
    xray_up = [s for s in samples if s.name == "xray_up" and s.labels.get("region") == "apac"]
    assert len(xray_up) == 1 and xray_up[0].value == 1.0

    # group_members uses matching region and xray target
    assert [m.name for m in apac_nodes or []] == ["apac-app-1"]
    assert [m.name for m in xray_nodes or []] == ["xray-apac"]


def test_bitbucket_mirror_state_lag_and_region_filter():
    now_ms = int((datetime.now(timezone.utc) - timedelta(seconds=120)).timestamp() * 1000)

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url.startswith("https://bb.corp.local"):
            if "/status" in url:
                return httpx.Response(200, json={"state": "RUNNING"})
            if "/rest/mirroring/latest/mirrorServers" in url:
                return httpx.Response(
                    200,
                    json={
                        "values": [
                            {"id": "apac-mirror", "name": "apac-mirror-1", "lastSeenDate": now_ms, "enabled": True},
                            {"id": "amer-mirror", "name": "amer-mirror-1", "lastSeenDate": now_ms, "enabled": True},
                        ]
                    },
                )
            if "/rest/mirroring/1.0/mirrors" in url:
                return httpx.Response(
                    200,
                    json={
                        "values": [
                            {"id": "apac-1", "name": "bb-mirror-apac-1", "enabled": True},
                            {"id": "amer-1", "name": "bb-mirror-amer-1", "enabled": True},
                        ]
                    },
                )
        if url.startswith("https://bb-apac.corp.local"):
            if "/status" in url:
                return httpx.Response(200, json={"state": "SYNCHRONIZED"})
            if "syncProgress" in url:
                raise AssertionError("syncProgress is not a Bitbucket Data Center endpoint and must not be called")
        return httpx.Response(404)

    app = AppFile(
        app="bitbucket",
        name="Bitbucket",
        owner_group="scm",
        snow_ci="CI-BB",
        components=[
            Component(id="url", kind="url", name="EMEA", owner_group="scm", region="emea", instance="emea", hosts=["https://bb.corp.local"]),
            Component(id="mirror-apac-url", kind="url", name="APAC Mirror", owner_group="scm", region="apac", role="mirror", instance="apac-mirror", hosts=["https://bb-apac.corp.local"]),
        ],
        node_groups=[
            NodeGroup(id="mirror-apac", name="APAC Mirrors", role="mirror", region="apac", expected_count=1),
        ],
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        samples = BitbucketPack().poll(app, http, lambda _: "tok")
        apac_m = BitbucketPack().group_members(app, app.node_groups[0], http, lambda _: "tok")

    last_seen = [s for s in samples if s.name == "bitbucket_mirror_last_seen_seconds" and s.labels.get("mirror") == "apac-mirror-1"]
    assert last_seen and last_seen[0].value >= 110.0

    m_state = [s for s in samples if s.name == "bitbucket_mirror_state" and s.labels.get("mirror") == "apac-mirror"]
    assert m_state and m_state[0].value == 1.0 and m_state[0].labels.get("state") == "SYNCHRONIZED"

    # Lag is derived from the upstream's lastSeenDate of each enabled mirror (no lag endpoint exists).
    m_lag = [s for s in samples if s.name == "bitbucket_mirror_sync_lag_seconds" and s.labels.get("mirror") == "apac-mirror-1"]
    assert m_lag and m_lag[0].value == last_seen[0].value

    assert [m.name for m in apac_m or []] == ["bb-mirror-apac-1"]
