"""Tests for Plan 9 Task 11: Jenkins operations screen."""
import httpx

from sentinel.inventory.models import AppFile, Component, NodeGroup
from sentinel.packs.jenkins.tab import fetch_jenkins_ops


def test_jenkins_ops_two_controllers_call_cap_and_no_metrics_plugin():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        path = req.url.path
        if path.endswith("/computer/api/json"):
            return httpx.Response(
                200,
                json={
                    "busyExecutors": 4,
                    "totalExecutors": 10,
                    "computer": [
                        {"displayName": "win-01", "offline": True, "offlineCauseReason": "disk full", "assignedLabels": [{"name": "win-build"}]},
                    ],
                },
            )
        if path.endswith("/queue/api/json"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {"task": {"name": "build-a"}, "inQueueSince": 1700000000000, "why": "Waiting for executor"}
                    ]
                },
            )
        if path.endswith("/pluginManager/api/json"):
            return httpx.Response(200, json={"plugins": [{"shortName": "git"}, {"shortName": "workflow"}]})
        if "/metrics/" in path:
            return httpx.Response(404)
        if path.endswith("/api/json"):
            return httpx.Response(200, headers={"X-Jenkins": "2.440.1"}, json={"mode": "NORMAL"})
        return httpx.Response(404)

    app = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        components=[Component(id="url", kind="url", name="UI", owner_group="devops", hosts=["https://oc-01.example.internal"])],
        node_groups=[
            NodeGroup(id="oc-01", name="OC 01", role="controller", expected_count=1, hosts=["https://oc-01.example.internal"], owner_group="devops"),
            NodeGroup(id="oc-02", name="OC 02", role="controller", expected_count=1, hosts=["https://oc-02.example.internal"], owner_group="devops"),
            NodeGroup(id="win-build", name="Win Build", role="build_agent", os="windows", expected_count=200, owner_group="devops"),
        ],
    )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    res = fetch_jenkins_ops(app, http, lambda _: "tok", max_calls_per_controller=200)

    assert len(res["controllers"]) == 2
    assert res["controllers"][0]["heap_pct"] == "not_configured"
    assert res["controllers"][0]["plugin_count"] == 2
    assert res["controllers"][0]["version"] == "2.440.1"
    assert len(res["queue"]) == 2
    assert len(calls) <= 2 * 200
