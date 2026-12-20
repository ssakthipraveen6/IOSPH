from datetime import datetime, timezone
import json

import httpx

from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.inventory.models import AppFile, Component, NodeGroup
from sentinel.packs.jenkins.poller import JenkinsPack


def _make_jenkins_app() -> AppFile:
    return AppFile(
        app="jenkins",
        name="CloudBees Jenkins",
        owner_group="devops-platform",
        snow_ci="CI-JENKINS",
        pack="jenkins",
        components=[
            Component(
                id="oc-01-url",
                kind="url",
                name="OC 01",
                owner_group="devops-platform",
                role="operations_center",
                instance="oc-01",
                region="emea",
                labels={"oc": "oc-01"},
                hosts=["https://oc01.corp.local"],
                secret="jenkins-ro",
            ),
            Component(
                id="oc-02-url",
                kind="url",
                name="OC 02",
                owner_group="devops-platform",
                role="operations_center",
                instance="oc-02",
                region="emea",
                labels={"oc": "oc-02"},
                hosts=["https://oc02.corp.local"],
                secret="jenkins-ro",
            ),
        ],
        node_groups=[
            NodeGroup(
                id="oc-01-controllers",
                name="OC 01 Controllers",
                role="controller",
                expected_count=2,
                parent="oc-01-url",
            ),
            NodeGroup(
                id="oc-02-controllers",
                name="OC 02 Controllers",
                role="controller",
                expected_count=2,
                parent="oc-02-url",
            ),
        ],
    )


def _mock_transport(slow_ctl: str | None = None) -> httpx.MockTransport:
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if slow_ctl and slow_ctl in url:
            raise httpx.ReadTimeout("controller timed out", request=request)

        # Operations Centers
        if url.startswith("https://oc01.corp.local"):
            if "/queue/api/json" in url:
                return httpx.Response(200, json={"items": []})
            if "/computer/api/json" in url:
                return httpx.Response(200, json={"busyExecutors": 0, "totalExecutors": 0, "computer": []})
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "name": "aps-ctl-1",
                            "fullName": "oc1/aps-ctl-1",
                            "_class": "com.cloudbees.opscenter.server.model.ManagedController",
                            "online": True,
                            "endpoint": "https://ctl1-aps.corp.local",
                        },
                        {
                            "name": "dev-ctl-1",
                            "fullName": "oc1/dev-ctl-1",
                            "_class": "com.cloudbees.opscenter.server.model.ManagedController",
                            "online": False,
                            "endpoint": "https://ctl1-dev.corp.local",
                        },
                    ]
                },
            )
        if url.startswith("https://oc02.corp.local"):
            if "/queue/api/json" in url:
                return httpx.Response(200, json={"items": []})
            if "/computer/api/json" in url:
                return httpx.Response(200, json={"busyExecutors": 0, "totalExecutors": 0, "computer": []})
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "name": "aps-ctl-2",
                            "fullName": "oc2/aps-ctl-2",
                            "_class": "com.cloudbees.opscenter.server.model.ManagedController",
                            "online": True,
                            "endpoint": "https://ctl2-aps.corp.local",
                        },
                        {
                            "name": "dev-ctl-2",
                            "fullName": "oc2/dev-ctl-2",
                            "_class": "com.cloudbees.opscenter.server.model.ManagedController",
                            "online": True,
                            "endpoint": "https://ctl2-dev.corp.local",
                        },
                    ]
                },
            )
        # Controllers
        if "/queue/api/json" in url:
            if "ctl1-aps" in url:
                return httpx.Response(
                    200,
                    json={
                        "items": [
                            {
                                "blocked": True,
                                "stuck": False,
                                "buildable": True,
                                "inQueueSince": now_ms - 1200_000,
                                "why": "Waiting for next available executor on 'win-build'",
                            },
                            {
                                "blocked": False,
                                "stuck": False,
                                "buildable": True,
                                "inQueueSince": now_ms - 300_000,
                                "assignedLabel": {"name": "win-build"},
                            },
                        ]
                    },
                )
            return httpx.Response(200, json={"items": []})
        if "/computer/api/json" in url:
            return httpx.Response(
                200,
                json={
                    "busyExecutors": 4,
                    "totalExecutors": 10,
                    "computer": [
                        {"offline": False, "assignedLabels": [{"name": "win-build"}]},
                        {"offline": True, "assignedLabels": [{"name": "linux-docker"}]},
                    ],
                },
            )
        return httpx.Response(404, text=json.dumps({"error": "not found"}))

    return httpx.MockTransport(handler)


def test_jenkins_multi_oc_polls_each_controller_and_infers_tier():
    pack = JenkinsPack()
    app = _make_jenkins_app()
    breakers = BreakerRegistry()
    with httpx.Client(transport=_mock_transport()) as http:
        samples = pack.poll(app, http, lambda _: "ro:tok", breakers=breakers)

    ctl_ups = {(s.labels.get("oc"), s.labels.get("controller"), s.labels.get("tier")): s.value for s in samples if s.name == "jenkins_controller_up"}
    assert ctl_ups == {
        ("oc-01", "oc1/aps-ctl-1", "aps"): 1.0,
        ("oc-01", "oc1/dev-ctl-1", "dev"): 0.0,
        ("oc-02", "oc2/aps-ctl-2", "aps"): 1.0,
        ("oc-02", "oc2/dev-ctl-2", "dev"): 1.0,
    }

    q_by_label = [s for s in samples if s.name == "jenkins_queue_by_label" and s.labels.get("controller") == "oc1/aps-ctl-1"]
    assert len(q_by_label) == 1
    assert q_by_label[0].labels["label"] == "win-build"
    assert q_by_label[0].value == 2.0

    oldest = [s for s in samples if s.name == "jenkins_queue_oldest_seconds" and s.labels.get("controller") == "oc1/aps-ctl-1"]
    assert oldest and oldest[0].value >= 1190.0

    online_lbl = [s for s in samples if s.name == "jenkins_agents_online" and s.labels.get("controller") == "oc1/aps-ctl-1"]
    assert {s.labels["label"]: s.value for s in online_lbl}["win-build"] == 1.0


def test_jenkins_slow_controller_only_affects_its_own_breaker():
    pack = JenkinsPack()
    app = _make_jenkins_app()
    breakers = BreakerRegistry()
    with httpx.Client(transport=_mock_transport(slow_ctl="ctl1-aps")) as http:
        samples = pack.poll(app, http, lambda _: "ro:tok", breakers=breakers)

    # ctl2-aps should still report queue length cleanly
    ctl2_q = [s for s in samples if s.name == "jenkins_queue_length" and s.labels.get("controller") == "oc2/aps-ctl-2"]
    assert len(ctl2_q) == 1 and ctl2_q[0].value == 0.0

    # ctl1-aps failure reported as unreachable pack_up with controller label
    ctl1_err = [s for s in samples if s.name == "pack_up" and s.labels.get("controller") == "oc1/aps-ctl-1"]
    assert len(ctl1_err) == 1 and ctl1_err[0].value == 0.0
    assert ctl1_err[0].labels.get("state") == "unreachable"


def test_jenkins_group_members_filtered_by_parent_oc():
    pack = JenkinsPack()
    app = _make_jenkins_app()
    with httpx.Client(transport=_mock_transport()) as http:
        m1 = pack.group_members(app, app.node_groups[0], http, lambda _: "ro:tok")
        m2 = pack.group_members(app, app.node_groups[1], http, lambda _: "ro:tok")
    assert [m.name for m in m1 or []] == ["oc1/aps-ctl-1", "oc1/dev-ctl-1"]
    assert [m.name for m in m2 or []] == ["oc2/aps-ctl-2", "oc2/dev-ctl-2"]


def test_jenkins_rules_load():
    rules = JenkinsPack().default_rules()
    ids = {r.id for r in rules}
    assert "jnk-controller-down" in ids
    assert "jnk-queue-oldest-warn" in ids
    assert "jnk-label-starvation" in ids
    assert "jnk-executors-busy" in ids
