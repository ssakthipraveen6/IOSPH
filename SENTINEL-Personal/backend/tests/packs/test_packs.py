import httpx

from sentinel.inventory.models import AppFile, Component
from sentinel.packs.artifactory.poller import ArtifactoryPack
from sentinel.packs.base import pack_for
from sentinel.packs.bitbucket.poller import BitbucketPack
from sentinel.packs.generic.poller import GenericPack
from sentinel.packs.jenkins.poller import JenkinsPack


def http_routes(routes: dict[str, dict]) -> httpx.Client:
    def handler(req: httpx.Request) -> httpx.Response:
        for prefix, payload in routes.items():
            if req.url.path.startswith(prefix):
                return httpx.Response(200, json=payload)
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def fake_secret(name: str) -> str:
    return "user:tok"


def make_app(app_id: str) -> AppFile:
    return AppFile(
        app=app_id,
        name=app_id.title(),
        owner_group="dev",
        snow_ci=f"CI-{app_id}",
        components=[Component(id="url", kind="url", name="URL", owner_group="dev", hosts=[f"https://{app_id}.local"])],
    )


def by_name(samples):
    return {s.name: s for s in samples}


def test_bitbucket_status_up():
    http = http_routes({"/status": {"state": "RUNNING"}})
    s = by_name(BitbucketPack().poll(make_app("bitbucket"), http, fake_secret))
    assert s["pack_up"].value == 1.0


def test_jenkins_blocked_queue():
    http = http_routes(
        {
            "/queue/api/json": {"items": [{"blocked": True, "stuck": False} for _ in range(4)]},
            "/computer/api/json": {"busyExecutors": 3, "totalExecutors": 8, "computer": [{"offline": False}, {"offline": True}]},
        }
    )
    s = by_name(JenkinsPack().poll(make_app("jenkins"), http, fake_secret))
    assert s["jenkins_blocked_items"].value == 4.0
    assert s["jenkins_offline_agents"].value == 1.0


def test_artifactory_storage_used_pct():
    http = http_routes({"/artifactory/api/storageinfo": {"fileStoreSummary": {"usedSpace": "60.5%"}}})
    s = by_name(ArtifactoryPack().poll(make_app("artifactory"), http, fake_secret))
    assert s["artifactory_storage_used_pct"].value == 60.5


def test_unknown_app_gets_generic_pack():
    assert isinstance(pack_for("custom-portal"), GenericPack)
