"""Tests for Plan 8 Task 5: Node groups with expected vs discovered members."""
from datetime import datetime, timezone
from pathlib import Path

import httpx

from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.health.groups import evaluate_group_health
from sentinel.inventory.loader import Inventory, InventoryStore
from sentinel.inventory.models import AppFile, Component, NodeGroup
from sentinel.jobs.registry import _groups
from sentinel.packs.base import Member, pack_for
from sentinel.stores.metrics import Sample
from sentinel.switches import Switches
from sentinel.worker import JobContext


def _now() -> datetime:
    return datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def _mock_http(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


class _FakeWriter:
    def __init__(self) -> None:
        self.samples: list[Sample] = []

    def write(self, samples: list[Sample]) -> None:
        self.samples.extend(samples)


def test_group_health_thresholds_and_errors():
    # 182 / 200 = 91%? Wait: 182/200 = 91%, let's test 178/200 (89% < 90% = warning) and 140/200 (70% < 75% = critical)
    # Also test custom warn_below_pct=92 -> 182/200 (91%) = warning
    assert evaluate_group_health(200, 182, warn_below_pct=92, crit_below_pct=75).status == "warning"
    assert evaluate_group_health(200, 140, warn_below_pct=90, crit_below_pct=75).status == "critical"
    assert evaluate_group_health(200, 200).status == "healthy"

    above = evaluate_group_health(200, 210)
    assert above.status == "healthy"
    assert above.note == "above expected: update the YAML"

    no_data = evaluate_group_health(200, None)
    assert no_data.status == "no_data"

    err = evaluate_group_health(200, None, error="connection refused")
    assert err.status == "error"
    assert "connection refused" in (err.reason or "")


def test_jenkins_group_members_fixture():
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        components=[Component(id="web", kind="url", name="UI", owner_group="devops", hosts=["https://jenkins.local"])],
        node_groups=[NodeGroup(id="win-build", name="Win Build", role="build_agent", expected_count=200, owner_group="devops")],
    )
    payload = {
        "computer": [
            {"displayName": "win-01", "offline": False, "idle": True, "assignedLabels": [{"name": "win-build"}]},
            {"displayName": "win-02", "offline": False, "idle": False, "assignedLabels": [{"name": "win-build"}]},
            {"displayName": "win-03", "offline": True, "idle": True, "assignedLabels": [{"name": "win-build"}]},
            {"displayName": "lin-01", "offline": False, "idle": True, "assignedLabels": [{"name": "linux-docker"}]},
        ]
    }
    http = _mock_http(lambda req: httpx.Response(200, json=payload))
    members = pack_for("jenkins").group_members(app, app.node_groups[0], http, lambda _: "")
    assert members is not None
    assert len(members) == 3
    states = {m.name: m.state for m in members}
    assert states == {"win-01": "idle", "win-02": "busy", "win-03": "offline"}


def test_teamcity_fortify_bitbucket_artifactory_group_members():
    # TeamCity
    tc_app = AppFile(
        app="teamcity",
        name="TeamCity",
        owner_group="devops",
        snow_ci="CI-TC",
        components=[Component(id="web", kind="url", name="UI", owner_group="devops", hosts=["https://tc.local"])],
        node_groups=[NodeGroup(id="agents", name="Agents", role="build_agent", expected_count=100, owner_group="devops")],
    )
    tc_http = _mock_http(
        lambda req: httpx.Response(200, json={"agent": [{"name": "tc-1", "connected": True}, {"name": "tc-2", "connected": False}]})
    )
    tc_members = pack_for("teamcity").group_members(tc_app, tc_app.node_groups[0], tc_http, lambda _: "")
    assert tc_members is not None and len(tc_members) == 2

    # Fortify
    fort_app = AppFile(
        app="fortify",
        name="Fortify",
        owner_group="secops",
        snow_ci="CI-FORT",
        components=[Component(id="web", kind="url", name="UI", owner_group="secops", hosts=["https://fort.local"])],
        node_groups=[NodeGroup(id="sensors", name="Sensors", role="scan_sensor", expected_count=20, owner_group="secops")],
    )
    fort_http = _mock_http(
        lambda req: httpx.Response(200, json={"data": [{"name": "sensor-1", "state": "ACTIVE"}]})
    )
    fort_members = pack_for("fortify").group_members(fort_app, fort_app.node_groups[0], fort_http, lambda _: "")
    assert fort_members is not None and len(fort_members) == 1 and fort_members[0].state == "online"

    # Bitbucket
    bb_app = AppFile(
        app="bitbucket",
        name="Bitbucket",
        owner_group="devops",
        snow_ci="CI-BB",
        components=[Component(id="web", kind="url", name="UI", owner_group="devops", hosts=["https://bb.local"])],
        node_groups=[NodeGroup(id="cluster-emea", name="Cluster", role="app_node", expected_count=15, owner_group="devops")],
    )
    bb_http = _mock_http(
        lambda req: httpx.Response(200, json={"nodes": [{"name": "bb-1", "state": "RUNNING"}]})
    )
    bb_members = pack_for("bitbucket").group_members(bb_app, bb_app.node_groups[0], bb_http, lambda _: "")
    assert bb_members is not None and len(bb_members) == 1

    # Artifactory
    art_app = AppFile(
        app="artifactory",
        name="Artifactory",
        owner_group="devops",
        snow_ci="CI-ART",
        components=[Component(id="web", kind="url", name="UI", owner_group="devops", hosts=["https://art.local"])],
        node_groups=[NodeGroup(id="app-emea", name="App EMEA", role="app_node", expected_count=4, owner_group="devops")],
    )
    art_http = _mock_http(
        lambda req: httpx.Response(200, json={"nodes": [{"node_id": "art-1", "state": "RUNNING"}]})
    )
    art_members = pack_for("artifactory").group_members(art_app, art_app.node_groups[0], art_http, lambda _: "")
    assert art_members is not None and len(art_members) == 1


def test_groups_job_skips_off_group_and_records_error_not_zero(tmp_path):
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        components=[Component(id="web", kind="url", name="UI", owner_group="devops", hosts=["https://jenkins.local"])],
        node_groups=[
            NodeGroup(id="win-build", name="Win Build", role="build_agent", expected_count=200, owner_group="devops"),
            NodeGroup(id="off-group", name="Off", role="build_agent", expected_count=10, owner_group="devops", enabled=False),
        ],
    )
    inv = Inventory(apps={"jenkins": app}, components={"jenkins/web": app.components[0]})
    store = InventoryStore(tmp_path)
    store._current = inv

    def _boom(req):
        raise httpx.ConnectError("connection refused")

    writer = _FakeWriter()
    ctx = JobContext(
        settings=Settings(inventory_dir=tmp_path),
        inventory_store=store,
        writer=writer,  # type: ignore[arg-type]
        now=_now(),
        http_factory=lambda: _mock_http(_boom),
        state={"switches": Switches({}, {}, inv, _now())},
    )
    _groups(ctx)

    # Error recorded for win-build, not 0 online
    err_samples = [
        s for s in writer.samples
        if s.name == "sentinel_group_state" and s.labels.get("group") == "win-build" and s.labels.get("state") == "error"
    ]
    assert len(err_samples) == 1
    assert not any(s.labels.get("group") == "off-group" for s in writer.samples)
