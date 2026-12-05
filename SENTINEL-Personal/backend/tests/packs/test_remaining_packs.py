import httpx

from sentinel.inventory.models import AppFile, Component
from sentinel.packs.fortify.poller import FortifyPack
from sentinel.packs.github.poller import GitHubPack
from sentinel.packs.nexusiq.poller import NexusIqPack
from sentinel.packs.sonarqube.poller import SonarQubePack
from sentinel.packs.teamcity.poller import TeamCityPack


def http_routes(routes: dict[str, dict | str]) -> httpx.Client:
    def handler(req: httpx.Request) -> httpx.Response:
        for prefix, payload in routes.items():
            if req.url.path.startswith(prefix):
                if isinstance(payload, str):
                    return httpx.Response(200, text=payload)
                return httpx.Response(200, json=payload)
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def app(app_id: str) -> AppFile:
    return AppFile(
        app=app_id,
        name=app_id,
        owner_group="dev",
        snow_ci=f"CI-{app_id}",
        components=[Component(id="url", kind="url", name="URL", owner_group="dev", hosts=[f"https://{app_id}.local"])],
    )


def by_name(samples):
    return {s.name: s for s in samples}


def test_remaining_packs_poll():
    tc = by_name(
        TeamCityPack().poll(
            app("teamcity"),
            http_routes({"/app/rest/buildQueue": {"count": 5}, "/app/rest/agents": {"count": 1}}),
            lambda _: "t",
        )
    )
    assert tc["pack_up"].value == 1.0
    assert tc["teamcity_build_queue"].value == 5.0
    assert tc["teamcity_offline_agents"].value == 1.0

    ft = by_name(FortifyPack().poll(app("fortify"), http_routes({"/ssc/api/v1/cloud/system/health": {"data": {"status": "UP"}}}), lambda _: "t"))
    assert ft["pack_up"].value == 1.0

    sq = by_name(
        SonarQubePack().poll(
            app("sonarqube"),
            http_routes({"/api/ce/activity_status": {"pending": 2, "inProgress": 1, "failing": 0, "pendingTime": 100}}),
            lambda _: "t",
        )
    )
    assert sq["sonarqube_ce_queue"].value == 2.0

    gh = by_name(
        GitHubPack().poll(
            app("github"),
            http_routes({"/api/v3/enterprise/stats/all": {"repos": {"total_repos": 100}, "users": {"total_users": 40}}}),
            lambda _: "t",
        )
    )
    assert gh["github_repos_total"].value == 100.0

    nx = by_name(NexusIqPack().poll(app("nexusiq"), http_routes({"/ping": "pong"}), lambda _: "u:p"))
    assert nx["pack_up"].value == 1.0
