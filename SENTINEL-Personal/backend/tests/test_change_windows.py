from datetime import datetime, timedelta, timezone
import httpx
from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component
from sentinel.itsm.models import Change, ChangeRow
from sentinel.main import create_app
from sentinel.maintenance import active_windows
from sentinel.stores.metrics import MetricsClient


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_change_overrunning_planned_end_still_holds_and_releases_30m_after_closed():
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    db = Component(id="db", kind="database", name="DB", owner_group="dba", snow_ci="CI-DB")
    ctl = Component(id="ctl", kind="server", name="Ctl", owner_group="dev", depends_on=["jenkins/db"])
    inv = Inventory(
        apps={"jenkins": AppFile(app="jenkins", name="Jenkins", owner_group="dev", snow_ci="CI-JNK", components=[db, ctl])},
        components={"jenkins/db": db, "jenkins/ctl": ctl},
    )
    graph = DependencyGraph(inv)

    open_chg = Change("CHG1", "CI-DB", "Upgrade", "Implement", t0, t0 + timedelta(hours=1), actual_start=t0, closed_at=None)
    wins = active_windows(t0 + timedelta(hours=2), inv, graph, changes=[open_chg])
    assert len(wins) == 1
    assert {"jenkins/db", "jenkins/ctl"} <= wins[0].components

    closed_chg = Change("CHG1", "CI-DB", "Upgrade", "Closed", t0, t0 + timedelta(hours=1), actual_start=t0, closed_at=t0 + timedelta(hours=2))
    assert len(active_windows(t0 + timedelta(hours=2, minutes=20), inv, graph, changes=[closed_chg])) == 1
    assert len(active_windows(t0 + timedelta(hours=2, minutes=35), inv, graph, changes=[closed_chg])) == 0


def test_upcoming_change_on_critical_component_is_risky(tmp_path):
    p = tmp_path / "apps"
    p.mkdir(parents=True)
    (p / "jenkins.yaml").write_text(
        "app: jenkins\nname: Jenkins\nowner_group: dev\nsnow_ci: CI-JNK\n"
        "components:\n  - id: db\n    kind: database\n    name: DB\n    owner_group: dba\n    snow_ci: CI-DB\n",
        encoding="utf-8",
    )

    def handler(_req):
        return httpx.Response(
            200,
            json={"status": "success", "data": {"result": [{"metric": {"sentinel_component": "jenkins/db"}, "value": [1999999999, "2"]}]}},
        )

    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    metrics = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)))
    app = create_app(settings, directory=FakeDir(), metrics=metrics)
    with app.state.session_factory() as s:
        s.add(
            ChangeRow(
                number="CHG9",
                ci="CI-DB",
                short_description="Patch",
                state="Scheduled",
                planned_start=datetime.now(timezone.utc) + timedelta(hours=2),
                planned_end=datetime.now(timezone.utc) + timedelta(hours=3),
            )
        )
        s.commit()

    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    chgs = c.get("/api/changes").json()["changes"]
    assert chgs[0]["number"] == "CHG9"
    assert chgs[0]["risky"] is True
