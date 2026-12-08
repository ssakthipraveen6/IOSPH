from datetime import datetime, timezone
import json
from pathlib import Path
import re
import httpx
import pytest
import yaml

from sentinel.inventory.loader import InventoryStore
from sentinel.inventory.models import AppFile, Component
from sentinel.packs.base import app_down_rules, pack_for

PACK_NAMES = [
    "jenkins",
    "artifactory",
    "bitbucket",
    "sonarqube",
    "teamcity",
    "github",
    "nexusiq",
    "fortify",
    "generic",
]


@pytest.mark.parametrize("name", PACK_NAMES)
def test_pack_contract_real_endpoints_and_no_literal_versions(name: str):
    packs_root = Path(__file__).parents[2] / "sentinel" / "packs"
    pdir = packs_root / name
    poller_src = (pdir / "poller.py").read_text(encoding="utf-8")
    assert not re.search(rf'return\s+\{{\s*"{name}":\s*"\d', poller_src), f"{name} has hardcoded version"

    __import__(f"sentinel.packs.{name}.poller")
    if (pdir / "signals.py").exists():
        sig_mod = __import__(f"sentinel.packs.{name}.signals", fromlist=["SIGNALS"])
        produced_by_collector = set(getattr(sig_mod, "PRODUCED_BY_COLLECTOR", set()))
    else:
        produced_by_collector = set()

    pack = pack_for(name)
    # Every pack gets the built-in "API unreachable" rule; its own rules.yaml may add more.
    probe_app = AppFile(app=name, name=name, owner_group="x", snow_ci="CI-X", pack=name)
    down = app_down_rules(probe_app, pack.key_signals(probe_app))
    assert len(pack.default_rules()) + len(down) >= 1
    assert all(f'sentinel_app="{name}"' in r.query for r in down)

    # 500 error -> pack_up{state="error"}
    http_500 = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(500, text="err")))
    app = AppFile(
        app=name,
        name=name.title(),
        owner_group="ops",
        snow_ci=f"CI-{name.upper()}",
        components=[Component(id="url", kind="url", name="Web", owner_group="ops", hosts=["https://app.local"], secret="tok")],
    )
    err_samples = pack.poll(app, http_500, lambda _k: "user:pass")
    assert len(err_samples) == 1
    assert err_samples[0].name == "pack_up"
    assert err_samples[0].value == 0.0
    assert err_samples[0].labels.get("state") == "error"

    # 401 -> auth_failed and sent Authorization header
    seen_auth = []

    def auth_handler(req: httpx.Request) -> httpx.Response:
        seen_auth.append(req.headers.get("Authorization", ""))
        return httpx.Response(401)

    http_401 = httpx.Client(transport=httpx.MockTransport(auth_handler))
    auth_samples = pack.poll(app, http_401, lambda _k: "user:pass")
    assert len(auth_samples) == 1
    assert auth_samples[0].name == "pack_up"
    assert auth_samples[0].labels.get("state") == "auth_failed"
    assert any(a for a in seen_auth), f"{name} sent no Authorization header"

    # Signals and rules metrics must be produced by poll() or PRODUCED_BY_COLLECTOR
    fixtures = sorted((pdir / "fixtures").glob("*.json"))
    assert len(fixtures) >= 1
    fixture_data = json.loads(fixtures[0].read_text(encoding="utf-8"))

    def ok_handler(req: httpx.Request) -> httpx.Response:
        if isinstance(fixture_data, dict) and "routes" in fixture_data:
            for prefix, payload in fixture_data["routes"].items():
                if req.url.path.startswith(prefix):
                    headers = fixture_data.get("headers", {})
                    if isinstance(payload, str):
                        return httpx.Response(200, text=payload, headers=headers)
                    return httpx.Response(200, json=payload, headers=headers)
        return httpx.Response(200, json=fixture_data if isinstance(fixture_data, dict) else {})

    http_ok = httpx.Client(transport=httpx.MockTransport(ok_handler))
    ok_samples = pack.poll(app, http_ok, lambda _k: "user:pass")
    polled_names = {s.name for s in ok_samples}
    allowed = polled_names | produced_by_collector

    for rule in pack.default_rules():
        assert rule.query in allowed, f"{name} rule {rule.id} query '{rule.query}' not in {allowed}"


def test_jenkins_real_endpoints_and_header_version():
    from sentinel.packs.jenkins.poller import JenkinsPack

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/json":
            return httpx.Response(200, json={"mode": "NORMAL"}, headers={"X-Jenkins": "2.479.1"})
        if req.url.path == "/queue/api/json":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {"blocked": True, "stuck": False, "buildable": False},
                        {"blocked": True, "stuck": True, "buildable": False},
                        {"blocked": False, "stuck": False, "buildable": True},
                    ]
                },
            )
        if req.url.path == "/computer/api/json":
            return httpx.Response(
                200,
                json={"busyExecutors": 6, "totalExecutors": 10, "computer": [{"offline": True}, {"offline": False}]},
            )
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="ops",
        snow_ci="CI-JNK",
        components=[Component(id="url", kind="url", name="Web", owner_group="ops", hosts=["https://jnk.local"], secret="jnk-tok")],
    )
    pack = JenkinsPack()
    assert pack.version(app, http, lambda _: "u:p") == {"jenkins": "2.479.1"}
    assert pack.licence(app, http, lambda _: "u:p") is None
    samples = {s.name: s.value for s in pack.poll(app, http, lambda _: "u:p")}
    assert samples["jenkins_blocked_items"] == 2.0
    assert samples["jenkins_stuck_items"] == 1.0
    assert samples["jenkins_queue_length"] == 3.0
    assert samples["jenkins_busy_executors"] == 6.0
    assert samples["jenkins_total_executors"] == 10.0
    assert samples["jenkins_offline_agents"] == 1.0


def test_bitbucket_real_licence_from_expiry_ms():
    from sentinel.packs.bitbucket.poller import BitbucketPack

    exp_ms = int(datetime(2027, 6, 1, tzinfo=timezone.utc).timestamp() * 1000)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/rest/api/1.0/admin/license":
            return httpx.Response(
                200,
                json={"expiryDate": exp_ms, "maximumNumberOfUsers": 500, "status": {"currentNumberOfUsers": 142}},
            )
        if req.url.path == "/rest/api/1.0/application-properties":
            return httpx.Response(200, json={"version": "8.19.0"})
        return httpx.Response(200, json={"state": "RUNNING"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    app = AppFile(
        app="bitbucket",
        name="Bitbucket",
        owner_group="ops",
        snow_ci="CI-BB",
        components=[Component(id="url", kind="url", name="Web", owner_group="ops", hosts=["https://bb.local"], secret="bb-tok")],
    )
    pack = BitbucketPack()
    assert pack.version(app, http, lambda _: "tok") == {"bitbucket": "8.19.0"}
    lic = pack.licence(app, http, lambda _: "tok")
    assert lic is not None
    assert lic.seats_used == 142
    assert lic.seats_total == 500
    assert lic.expires_at == datetime(2027, 6, 1, tzinfo=timezone.utc)


def test_inventory_example_loads_all_three_apps_cleanly():
    inv_dir = Path(__file__).parents[3] / "fixtures/inventory-example"
    store = InventoryStore(inv_dir)
    res = store.reload()
    assert res.errors == []
    assert {"jenkins", "artifactory", "bitbucket"}.issubset(set(store.current.apps.keys()))
