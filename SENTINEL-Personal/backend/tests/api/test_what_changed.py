"""What changed per app: one list from ServiceNow, maintenance, host files, fix actions and new links."""

from datetime import datetime, timedelta, timezone

from sentinel.actions.runner import ActionRunRow
from sentinel.changes_store import HostChangeRow
from sentinel.inventory.links import DiscoveredLinkRow
from sentinel.itsm.models import ChangeRow
from sentinel.maintenance import MaintenanceWindowRow
from tests.api.test_env_toggle import PROD, _app
from tests.api.test_validation2_fixes import _auth_client


def _seed(app):
    now = datetime.now(timezone.utc)
    with app.state.session_factory() as s:
        s.add_all([
            ChangeRow(number="CHG1", ci="CI-JNK-CTL-01", short_description="Patch controller", state="implement",
                      planned_start=now - timedelta(hours=3), actual_start=now - timedelta(hours=2)),
            ChangeRow(number="CHG-OLD", ci="CI-JNK-CTL-01", short_description="Old change", state="closed",
                      planned_start=now - timedelta(days=5), actual_start=now - timedelta(days=5), closed_at=now - timedelta(days=5)),
            ChangeRow(number="CHG-OTHER", ci="CI-SOMEONE-ELSE", short_description="Not ours", state="implement",
                      planned_start=now - timedelta(hours=1)),
            MaintenanceWindowRow(id="mw1", scope={"app": "jenkins"}, start=now - timedelta(hours=1),
                                 end=now + timedelta(hours=1), reason="Agent upgrade", created_by="ops"),
            HostChangeRow(id="hc1", host="jnk-ctl-01", app="jenkins", component="jenkins/controller-1",
                          path="/etc/jenkins.conf", change="modified", at=now - timedelta(minutes=30)),
            ActionRunRow(id="run1", request_id="req1", component_id="jenkins/controller-1", action_id="restart",
                         state="ok", output_tail="", started_at=now - timedelta(minutes=20), ended_at=now - timedelta(minutes=19),
                         run_by="op1"),
            DiscoveredLinkRow(id="probe|jenkins/controller-1|shared/nas-emea|mounts", source="probe", kind="mounts",
                              src="jenkins/controller-1", dst="shared/nas-emea", confidence=0.9,
                              first_seen=now - timedelta(minutes=10), last_seen=now),
        ])
        s.commit()


def test_what_changed_merges_all_sources_newest_first(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    _seed(app)
    c = _auth_client(app)
    body = c.get("/api/apps/jenkins/what-changed", headers=PROD).json()
    sources = [i["source"] for i in body["items"]]
    assert sources == ["new_link", "fix_action", "host_file", "maintenance", "servicenow"]
    assert body["counts"] == {"new_link": 1, "fix_action": 1, "host_file": 1, "maintenance": 1, "servicenow": 1}
    chg = body["items"][-1]
    assert chg["ref"] == "CHG1" and chg["component"] == "jenkins/controller-1"
    assert "CHG-OLD" not in {i["ref"] for i in body["items"]}
    # a longer window picks up the 5-day-old change
    week = c.get("/api/apps/jenkins/what-changed?hours=168", headers=PROD).json()
    assert "CHG-OLD" in {i["ref"] for i in week["items"]}


def test_what_changed_filters_by_component_and_host(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    _seed(app)
    c = _auth_client(app)
    by_host = c.get("/api/apps/jenkins/what-changed?host=jnk-ctl-01", headers=PROD).json()
    assert [i["source"] for i in by_host["items"]] == ["host_file"]
    by_comp = c.get("/api/apps/jenkins/what-changed?component=jenkins/controller-1", headers=PROD).json()
    assert {i["source"] for i in by_comp["items"]} == {"new_link", "fix_action", "host_file", "servicenow", "maintenance"}


def test_what_changed_rejects_unknown_app_and_bad_window(tmp_path, monkeypatch):
    c = _auth_client(_app(tmp_path, monkeypatch))
    assert c.get("/api/apps/no-such/what-changed", headers=PROD).status_code == 404
    assert c.get("/api/apps/jenkins/what-changed?hours=0", headers=PROD).status_code == 422
    assert c.get("/api/apps/jenkins/what-changed?hours=999", headers=PROD).status_code == 422
