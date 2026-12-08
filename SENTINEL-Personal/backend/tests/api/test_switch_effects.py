"""Enable/disable must show on every screen at once, keys must exist, and pauses must end (3 Dec 2026)."""
from datetime import datetime, timedelta, timezone

from sentinel.health.rollup import ComponentState, app_status, apply_switches
from sentinel.switches import Switches, SwitchState, _admin_state_from_entry

from tests.api.test_env_toggle import PROD, _app
from tests.api.test_validation2_fixes import _auth_client


def _csrf(client):
    client.cookies.set("sentinel_csrf", "t0k")
    return {"X-CSRF-Token": "t0k", **PROD}


def test_app_off_shows_disabled_everywhere_at_once(tmp_path, monkeypatch):
    client = _auth_client(_app(tmp_path, monkeypatch))
    assert client.put("/api/switches/app/jenkins", json={"on": False, "reason": "test"}, headers=_csrf(client)).status_code == 200
    status = lambda lst, key: next(a for a in lst if a.get("app", a.get("app_id")) == "jenkins")["status"]
    assert status(client.get("/api/apps", headers=PROD).json()["apps"], "app") == "disabled"
    assert client.get("/api/apps/jenkins", headers=PROD).json()["status"] == "disabled"
    assert status(client.get("/api/health", headers=PROD).json()["apps"], "app_id") == "disabled"
    assert status(client.get("/api/status", headers=PROD).json()["tools"], "app") == "disabled"
    comps = client.get("/api/apps/jenkins", headers=PROD).json()["components"]
    assert {c["status"] for c in comps} == {"disabled"}
    assert "Switched off" in comps[0]["reason"]


def test_component_and_group_off(tmp_path, monkeypatch):
    client = _auth_client(_app(tmp_path, monkeypatch))
    h = _csrf(client)
    client.put("/api/switches/component/jenkins/controller-1", json={"on": False, "reason": "patching"}, headers=h)
    comp = next(c for c in client.get("/api/apps/jenkins", headers=PROD).json()["components"] if c["id"] == "jenkins/controller-1")
    assert comp["status"] == "disabled" and "patching" in comp["reason"]
    client.put("/api/switches/group/jenkins/linux-docker", json={"on": False, "reason": "rebuild"}, headers=h)
    grp = client.get("/api/apps/jenkins/groups/linux-docker", headers=PROD).json()
    assert grp["status"] == "disabled" and "rebuild" in grp["reason"]
    est = next(a for a in client.get("/api/estate", headers=PROD).json()["apps"] if a["app"] == "jenkins")
    assert next(g for g in est["node_groups"] if g["id"] == "linux-docker")["status"] == "disabled"


def test_unknown_kind_or_key_is_refused(tmp_path, monkeypatch):
    client = _auth_client(_app(tmp_path, monkeypatch))
    h = _csrf(client)
    assert client.put("/api/switches/foo/bar", json={"on": False, "reason": "x"}, headers=h).status_code == 400
    assert client.put("/api/switches/app/no-such-app", json={"on": False, "reason": "x"}, headers=h).status_code == 404
    # A staging component can be switched while PROD is selected.
    assert client.put("/api/switches/component/jenkins/stg-controller", json={"on": False, "reason": "x"}, headers=h).status_code == 200


def test_pause_ends_by_itself():
    now = datetime.now(timezone.utc)
    entry = {"on": False, "by": "dev", "reason": "window", "until": (now - timedelta(minutes=1)).isoformat()}
    assert _admin_state_from_entry(entry, now).on is True
    entry["until"] = (now + timedelta(minutes=5)).isoformat()
    st = _admin_state_from_entry(entry, now)
    assert st.on is False and st.source == "pause"


def test_all_components_off_is_disabled_not_healthy():
    from sentinel.inventory.loader import InventoryStore
    from pathlib import Path

    store = InventoryStore(Path(__file__).parents[3] / "fixtures/inventory-example", default_env="prod")
    store.reload()
    inv = store.everything
    now = datetime.now(timezone.utc)
    admin = {f"component:{c}": SwitchState(on=False, source="admin") for c in inv.components if c.startswith("artifactory/")}
    sw = Switches(None, admin, inv, now)
    states = {c: ComponentState(component_id=c, status="healthy", last_seen=now) for c in inv.components}
    assert app_status("artifactory", apply_switches(states, inv, sw), inv).status == "disabled"
