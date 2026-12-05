"""Find asset box in the header (5 Dec 2026)."""
from datetime import datetime, timezone

from sentinel.correlate.engine import ProblemRow
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import ChangeRow

from tests.api.test_env_toggle import PROD, STG, _app
from tests.api.test_validation2_fixes import _auth_client


def _find(client, q, headers=PROD):
    r = client.get("/api/search", params={"q": q}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["results"]


def test_finds_app_component_and_host(tmp_path, monkeypatch):
    client = _auth_client(_app(tmp_path, monkeypatch))
    apps = _find(client, "jenkins")
    assert apps[0] == {**apps[0], "kind": "app", "id": "jenkins", "link": "/apps/jenkins"}

    hosts = [r for r in _find(client, "jnk-ctl-01") if r["kind"] == "host"]
    assert hosts and hosts[0]["link"] == "/hosts/jnk-ctl-01"
    assert "Jenkins" in hosts[0]["detail"]

    comps = [r for r in _find(client, "jnk-ctl-01") if r["kind"] == "component"]
    assert any(c["link"] == "/apps/jenkins/controller-1" for c in comps)

    # ServiceNow CI names find their component too.
    assert any(r["id"] == "jenkins/stg-controller" for r in _find(client, "ci-jnk-stg-ctl", STG))


def test_follows_the_prod_stg_toggle(tmp_path, monkeypatch):
    client = _auth_client(_app(tmp_path, monkeypatch))
    assert any(r["id"] == "jnk-stg-ctl-01" for r in _find(client, "jnk-stg-ctl", STG))
    assert not any(r["id"] == "jnk-stg-ctl-01" for r in _find(client, "jnk-stg-ctl", PROD))


def test_finds_tickets(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    client = _auth_client(app)
    now = datetime.now(timezone.utc)
    with app.state.session_factory() as s:
        s.add(ChangeRow(number="CHG0012345", ci="CI-JENKINS-PROD", short_description="Patch controllers", state="Scheduled",
                        planned_start=now))
        s.add(ProblemRow(id="PRB-4711", status="open", root="jenkins/controller-1", layer="app", confidence=0.9,
                         candidates=[], affected_components=["jenkins/controller-1"], affected_apps=["jenkins"],
                         at_risk_apps=[], started_at=now, alerts=[]))
        s.commit()
    assert [r["link"] for r in _find(client, "chg0012345")] == ["/changes"]
    assert [r["kind"] for r in _find(client, "prb-4711")] == ["problem"]


def test_short_query_is_refused(tmp_path, monkeypatch):
    client = _auth_client(_app(tmp_path, monkeypatch))
    assert client.get("/api/search", params={"q": "j"}).status_code == 422


def test_ip_from_hosts_file(tmp_path):
    (tmp_path / "apps").mkdir()
    (tmp_path / "hosts").mkdir()
    (tmp_path / "apps" / "demo.yaml").write_text(
        "app: demo\nname: Demo\nowner_group: ops\nsnow_ci: CI-DEMO\n"
        "components:\n  - id: web\n    kind: server\n    name: Web\n    owner_group: ops\n    hosts_from: web\n"
    )
    (tmp_path / "hosts" / "demo.ini").write_text("[linux]\nweb-01 ansible_host=10.1.2.3\n\n[web]\nweb-01\n")
    store = InventoryStore(tmp_path)
    result = store.reload()
    assert not result.errors, result.errors
    assert store.current.host_ip == {"web-01": "10.1.2.3"}
    from sentinel.api.search import search_inventory

    hits = search_inventory(store.current, "10.1.2")
    assert hits[0]["kind"] == "host" and hits[0]["id"] == "web-01" and "10.1.2.3" in hits[0]["detail"]
