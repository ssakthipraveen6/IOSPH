"""Fixture-based tests for Plan 8 Task 7 packs: aquasec, argocd, argoworkflows, performancecenter, internal_service."""
import httpx
import pytest

from sentinel.inventory.models import AppFile, Component, NodeGroup
from sentinel.packs.base import pack_for


def _app(app_id: str, pack: str | None = None, groups: list[NodeGroup] | None = None) -> AppFile:
    return AppFile(
        app=app_id,
        name=app_id.title(),
        owner_group="devops",
        snow_ci=f"CI-{app_id.upper()}",
        pack=pack,
        components=[
            Component(
                id="web",
                kind="url",
                name="UI",
                owner_group="devops",
                hosts=[f"https://{app_id}.example.internal"],
                secret=f"{app_id}-token",
            )
        ],
        node_groups=groups or [],
    )


def _mock_http(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    "pack_name,app_id,ok_body",
    [
        ("aquasec", "aquasec", {"status": "ok"}),
        ("argocd", "argocd", {"Version": "v2.11.0"}),
        ("argoworkflows", "argoworkflows", {"version": "v3.5.0"}),
        ("performancecenter", "performancecenter", {"status": "UP"}),
        ("internal_service", "otkr", {"status": "ok"}),
    ],
)
def test_pack_healthcheck_healthy_401_and_unreachable(pack_name, app_id, ok_body):
    app = _app(app_id, pack=pack_name)
    pack = pack_for(pack_name)

    # Healthy
    http_ok = _mock_http(lambda req: httpx.Response(200, json=ok_body))
    res_ok = pack.healthcheck(app, http_ok, lambda _: "tok")
    assert res_ok.ok is True
    assert res_ok.state == "ok"

    # 401 Auth failure
    http_401 = _mock_http(lambda req: httpx.Response(401, json={"error": "unauthorized"}))
    res_401 = pack.healthcheck(app, http_401, lambda _: "bad-tok")
    assert res_401.ok is False
    assert "401" in res_401.detail

    # Unreachable
    def _boom(req):
        raise httpx.ConnectError("unreachable")

    http_down = _mock_http(_boom)
    res_down = pack.healthcheck(app, http_down, lambda _: "tok")
    assert res_down.ok is False
    assert res_down.state == "error"


def test_pack_signals_and_log_patterns_for_all_new_packs():
    for pack_name, app_id in (
        ("aquasec", "aquasec"),
        ("argocd", "argocd"),
        ("argoworkflows", "argoworkflows"),
        ("performancecenter", "performancecenter"),
        ("internal_service", "otkr"),
    ):
        app = _app(app_id, pack=pack_name)
        pack = pack_for(pack_name)
        assert len(pack.key_signals(app)) >= 2
        assert len(pack.log_patterns(app)) >= 2
        assert isinstance(pack.default_rules(), list)


def test_bitbucket_external_uses_bitbucket_pack():
    app = _app("bitbucket-external", pack="bitbucket")
    pack = pack_for(app.pack or app.app)
    http = _mock_http(lambda req: httpx.Response(200, json={"state": "RUNNING"}))
    chk = pack.healthcheck(app, http, lambda _: "tok")
    assert chk.ok is True
    assert len(pack.key_signals(app)) >= 4


def test_aquasec_and_argocd_poll_and_groups():
    aqua = _app(
        "aquasec",
        groups=[NodeGroup(id="enforcers", name="Enforcers", role="enforcer", expected_count=50, owner_group="secops")],
    )
    aqua_pack = pack_for("aquasec")
    http = _mock_http(
        lambda req: httpx.Response(200, json={"result": [{"logicalname": "enf-1", "status": "connected"}]})
        if "enforcers" in str(req.url)
        else httpx.Response(200, json={"count": 3})
    )
    samples = aqua_pack.poll(aqua, http, lambda _: "tok")
    assert any(s.name == "pack_up" and s.value == 1.0 for s in samples)
    members = aqua_pack.group_members(aqua, aqua.node_groups[0], http, lambda _: "tok")
    # Plan 18b Answer C: Aqua is a single URL with no enforcers; group_members returns None.
    assert members is None

    argo = _app("argocd")
    argo_pack = pack_for("argocd")
    argo_http = _mock_http(
        lambda req: httpx.Response(
            200,
            json={
                "items": [
                    {"metadata": {"name": "app1"}, "status": {"sync": {"status": "OutOfSync"}, "health": {"status": "Healthy"}}},
                    {"metadata": {"name": "app2"}, "status": {"sync": {"status": "Synced"}, "health": {"status": "Degraded"}}},
                ]
            },
        )
    )
    argo_samples = argo_pack.poll(argo, argo_http, lambda _: "tok")
    by_name = {s.name: s.value for s in argo_samples}
    assert by_name["argocd_apps_out_of_sync"] == 1.0
    assert by_name["argocd_apps_degraded"] == 1.0
