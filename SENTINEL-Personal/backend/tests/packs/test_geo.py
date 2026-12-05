from sentinel.packs.artifactory.geo import replication_lag


def test_geo_tab_computes_lag_per_target():
    fixture = {
        "targets": [
            {"site": "sg", "lag_seconds": 12.5, "status": "ok"},
            {"site": "lon", "lag_seconds": 450.0, "status": "lagging"},
        ]
    }
    res = replication_lag(fixture)
    assert res == [
        {"site": "sg", "lag_seconds": 12.5, "status": "ok"},
        {"site": "lon", "lag_seconds": 450.0, "status": "lagging"},
    ]


def test_lag_worked_out_from_last_completed_and_url_host():
    from datetime import datetime, timezone

    now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
    res = replication_lag(
        {"targets": [{"url": "https://art-lon.corp/artifactory/libs", "status": "ok", "lastCompleted": "2026-12-04T09:55:00Z"},
                     {"url": "https://art-sg.corp/artifactory/libs", "status": "failure"}]},
        now,
    )
    assert res == [
        {"site": "art-lon.corp", "lag_seconds": 300.0, "status": "ok"},
        {"site": "art-sg.corp", "lag_seconds": None, "status": "failure"},
    ]


def test_artifactory_poll_writes_replication_lag():
    import httpx

    from sentinel.inventory.models import AppFile, Component
    from sentinel.packs.artifactory.poller import ArtifactoryPack

    def handler(req):
        p = req.url.path
        if p.endswith("/api/storageinfo"):
            return httpx.Response(200, json={"storage_used_pct": 40.0})
        if p.endswith("/api/replications"):
            return httpx.Response(200, json=[{"repoKey": "libs-release", "enabled": True}, {"repoKey": "off", "enabled": False}])
        if p.endswith("/api/replication/libs-release"):
            return httpx.Response(200, json={"targets": [{"url": "https://art-lon.corp/x", "status": "ok", "lastCompleted": "2000-01-01T00:00:00Z"}]})
        return httpx.Response(404)

    url = Component(id="url", kind="url", name="Art URL", owner_group="x", hosts=["https://art.corp"])
    app = AppFile(app="artifactory", name="Art", owner_group="x", snow_ci="CI", components=[url])
    samples = ArtifactoryPack().poll(app, httpx.Client(transport=httpx.MockTransport(handler)), lambda _: "")
    lag = [s for s in samples if s.name == "artifactory_replication_lag_seconds"]
    assert len(lag) == 1 and lag[0].labels["repo"] == "libs-release" and lag[0].labels["site"] == "art-lon.corp"
    assert lag[0].value > 0
    assert any(s.name == "artifactory_storage_used_pct" for s in samples)
