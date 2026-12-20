from datetime import datetime, timedelta, timezone

import httpx

from sentinel.inventory.models import AppFile, Component
from sentinel.packs.aquasec.poller import AquaSecPack
from sentinel.packs.argocd.poller import ArgoCdPack
from sentinel.packs.argoworkflows.poller import ArgoWorkflowsPack


def _iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def test_argocd_poll_missing_stuck_sync_failed_and_clusters():
    now = datetime.now(timezone.utc)
    started_old = _iso(now - timedelta(minutes=45))
    started_fresh = _iso(now - timedelta(minutes=5))

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v1/applications":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "metadata": {"name": "app-1"},
                            "status": {
                                "sync": {"status": "OutOfSync"},
                                "health": {"status": "Degraded"},
                                "operationState": {"phase": "Failed", "startedAt": started_fresh},
                            },
                        },
                        {
                            "metadata": {"name": "app-2"},
                            "status": {
                                "sync": {"status": "Synced"},
                                "health": {"status": "Progressing"},
                                "operationState": {"phase": "Running", "startedAt": started_old},
                            },
                        },
                        {
                            "metadata": {"name": "app-3"},
                            "status": {
                                "sync": {"status": "Synced"},
                                "health": {"status": "Missing"},
                            },
                        },
                    ]
                },
            )
        if req.url.path == "/api/v1/clusters":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {"name": "emea-main", "connectionState": {"status": "Successful"}},
                        {"name": "apac-build", "connectionState": {"status": "Failed"}},
                    ]
                },
            )
        return httpx.Response(404)

    app = AppFile(
        app="argocd",
        name="Argo CD",
        owner_group="platform",
        snow_ci="CI-ARGO",
        components=[Component(id="url", kind="url", name="Argo", owner_group="platform", hosts=["https://argo.corp.local"])],
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        samples = ArgoCdPack().poll(app, http, lambda _: "tok")
    by_name = {s.name: s.value for s in samples if "cluster" not in s.labels}
    assert by_name["argocd_apps_out_of_sync"] == 1.0
    assert by_name["argocd_apps_degraded"] == 1.0
    assert by_name["argocd_apps_missing"] == 1.0
    assert by_name["argocd_apps_progressing_stuck"] == 1.0
    assert by_name["argocd_sync_failed"] == 1.0

    clusters = {s.labels["cluster"]: s.value for s in samples if s.name == "argocd_cluster_connected"}
    assert clusters == {"emea-main": 1.0, "apac-build": 0.0}
    assert len(ArgoCdPack().default_rules()) >= 4


def test_argoworkflows_namespace_field_selector_and_window():
    now = datetime.now(timezone.utc)
    seen_urls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_urls.append(str(req.url))
        return httpx.Response(
            200,
            json={
                "items": [
                    {"metadata": {"name": "wf-old-fail"}, "status": {"phase": "Failed", "finishedAt": _iso(now - timedelta(hours=3))}},
                    {"metadata": {"name": "wf-recent-fail"}, "status": {"phase": "Error", "finishedAt": _iso(now - timedelta(minutes=20))}},
                    {"metadata": {"name": "wf-run"}, "status": {"phase": "Running", "startedAt": _iso(now - timedelta(minutes=90))}},
                    {"metadata": {"name": "wf-pend"}, "status": {"phase": "Pending"}},
                ]
            },
        )

    app = AppFile(
        app="argoworkflows",
        name="Argo Workflows",
        owner_group="platform",
        snow_ci="CI-ARGOWF",
        components=[
            Component(
                id="url",
                kind="url",
                name="Argo WF",
                owner_group="platform",
                labels={"namespace": "ci-pipelines"},
                hosts=["https://argowf.corp.local"],
            )
        ],
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        samples = ArgoWorkflowsPack().poll(app, http, lambda _: "tok")

    assert any("/api/v1/workflows/ci-pipelines" in u for u in seen_urls)
    assert any("fields=" in u for u in seen_urls)

    by_name = {s.name: s.value for s in samples}
    assert by_name["argoworkflows_running"] == 1.0
    assert by_name["argoworkflows_pending"] == 1.0
    assert by_name["argoworkflows_failed"] == 2.0
    assert by_name["argoworkflows_failed_1h"] == 1.0
    assert by_name["argoworkflows_oldest_running_seconds"] >= 5300.0
    assert len(ArgoWorkflowsPack().default_rules()) >= 2


def test_aquasec_failed_scans_licence_and_rules():
    exp = (datetime.now(timezone.utc) + timedelta(days=25)).isoformat().replace("+00:00", "Z")

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v2/scanqueue/summary":
            return httpx.Response(200, json={"count": 42, "failed": 3})
        if req.url.path == "/api/v1/settings/license":
            return httpx.Response(200, json={"expiration_date": exp, "images_scanned": 120, "images_limit": 500})
        return httpx.Response(404)

    app = AppFile(
        app="aquasec",
        name="AquaSec",
        owner_group="secops",
        snow_ci="CI-AQUA",
        components=[Component(id="url", kind="url", name="Aqua", owner_group="secops", hosts=["https://aqua.corp.local"])],
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        samples = AquaSecPack().poll(app, http, lambda _: "tok")
        lic = AquaSecPack().licence(app, http, lambda _: "tok")

    by_name = {s.name: s.value for s in samples}
    assert by_name["aquasec_scan_queue"] == 42.0
    assert by_name["aquasec_failed_scans"] == 3.0
    assert lic is not None
    assert 23 <= lic.days_left <= 26
    assert lic.seats_used == 120
    assert lic.seats_total == 500
    assert len(AquaSecPack().default_rules()) >= 1
