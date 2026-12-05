from datetime import datetime, timedelta, timezone

from sentinel.api.inbox import InboxItem, check_escalations


def test_unacknowledged_critical_escalates_at_15m_and_snoozed_does_not():
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    crit = InboxItem(id="a1", severity="critical", component_id="jenkins/db", started_at=t0)
    snoozed = InboxItem(id="a2", severity="critical", component_id="jenkins/vip", started_at=t0, snoozed_until=t0 + timedelta(hours=1))
    sent = []
    check_escalations([crit, snoozed], t0 + timedelta(minutes=15), secondary_email="sec@corp", send_fn=lambda item, to: sent.append((item.id, to)))
    assert sent == [("a1", "sec@corp")]



def test_ack_and_rota_upload_api(tmp_path):
    import csv
    import io

    from fastapi.testclient import TestClient

    from sentinel.alerts.engine import AlertRow
    from sentinel.auth.ldap import DirectoryUser
    from sentinel.config import Settings
    from sentinel.main import create_app

    class FakeDir:
        def authenticate(self, username, password):
            groups = {"op": ["sentinel-operators"], "mgr": ["sentinel-managers"], "v": ["sentinel-viewers"]}[username]
            return DirectoryUser(username=username, display_name=username, email="", groups=groups)

    (tmp_path / "apps").mkdir()
    app = create_app(Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:", oncall_region="UTC"), directory=FakeDir())
    with app.state.session_factory() as s:
        s.add(AlertRow(id="a1", rule_id="r", component_id="x/y", severity="critical", started_at=datetime.now(timezone.utc)))
        s.commit()

    def login(name):
        c = TestClient(app)
        c.post("/api/auth/login", json={"username": name, "password": "pw"})
        return c, {"X-CSRF-Token": c.cookies.get("sentinel_csrf", "")}

    v, hv = login("v")
    assert v.post("/api/inbox/a1/ack", headers=hv).status_code == 403
    op, ho = login("op")
    r = op.post("/api/inbox/a1/ack", headers=ho)
    assert r.status_code == 200 and r.json()["acknowledged_by"] == "op"
    assert op.get("/api/inbox").json()["items"][0]["acknowledged_by"] == "op"
    assert op.post("/api/inbox/nope/ack", headers=ho).status_code == 404

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Region", "Primary", "Secondary", "Manager"])
    w.writerow([datetime.now(timezone.utc).date().isoformat(), "UTC", "p@corp", "sec@corp", "m@corp"])
    assert op.post("/api/oncall/rota?fmt=csv", content=buf.getvalue(), headers=ho).status_code == 403
    mgr, hm = login("mgr")
    assert mgr.post("/api/oncall/rota?fmt=csv", content="Date\nbad", headers=hm).status_code == 400
    r = mgr.post("/api/oncall/rota?fmt=csv", content=buf.getvalue(), headers=hm)
    assert r.status_code == 200 and r.json() == {"saved": 1}
    cur = v.get("/api/oncall/current").json()
    assert cur["shift"]["secondary"] == "sec@corp"
