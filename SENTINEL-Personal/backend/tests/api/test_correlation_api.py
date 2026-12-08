"""GET /api/correlation/{problem_id}: chain, candidates, timeline and blast radius of one problem."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from sentinel.alerts.engine import AlertRow
from sentinel.auth.ldap import DirectoryUser
from sentinel.changes_store import HostChangeRow
from sentinel.config import Settings
from sentinel.correlate.engine import ProblemRow
from sentinel.inventory.depmap import Link, avi_node, host_node
from sentinel.inventory.links import record_links
from sentinel.itsm.models import ChangeRow
from sentinel.main import create_app
from tests.conftest import copy_example_hosts

EXAMPLE = Path(__file__).parents[3] / "fixtures/inventory-example"


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def _client(tmp_path):
    (tmp_path / "apps").mkdir()
    for name in ("jenkins", "bitbucket", "sonarqube"):
        (tmp_path / "apps" / f"{name}.yaml").write_text((EXAMPLE / "apps" / f"{name}.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "shared.yaml").write_text((EXAMPLE / "shared.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    copy_example_hosts(tmp_path / "apps")
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'db.sqlite'}")
    app = create_app(settings, directory=_FakeDir())
    return app, TestClient(app)


def _seed(app, start: datetime) -> None:
    with Session(app.state.engine) as s:
        s.add(ProblemRow(
            id="p1", status="open", root="shared/nas-emea", layer="storage", confidence=0.9,
            candidates=[
                {"component_id": "shared/nas-emea", "score": 20.0, "reasons": ["NAS latency elevated on 2 apps"]},
                {"component_id": "jenkins/db", "score": 2.0, "reasons": ["started first"]},
            ],
            affected_components=["jenkins", "bitbucket/url"], affected_apps=["app:jenkins", "app:bitbucket"],
            at_risk_apps=[], started_at=start, likely_change="CHG100", alerts=["a1", "a2"], folded_alerts=2,
        ))
        s.add(AlertRow(id="a1", rule_id="jenkins_api_down", component_id="jenkins", started_at=start, severity="critical", last_value=0.0))
        s.add(AlertRow(id="a2", rule_id="bitbucket_url_down", component_id="bitbucket/url", started_at=start + timedelta(minutes=3), severity="critical"))
        s.add(ChangeRow(number="CHG100", ci="CI-JENKINS-PROD", short_description="Patch", state="Closed", closed_at=start - timedelta(minutes=20)))
        s.add(ChangeRow(number="CHG-OLD", ci="CI-JENKINS-PROD", short_description="Old", state="Closed", closed_at=start - timedelta(days=3)))
        s.add(HostChangeRow(id="h1", host="jnk-ctl-01", app="jenkins", component="jenkins/controller-1", path="/etc/jenkins.conf", change="modified", at=start - timedelta(minutes=5)))
        record_links(s, [Link(avi_node("FILL-bitbucket-vs"), host_node("rogue-01"), "routes_to", "avi")], datetime.now(timezone.utc))
        s.commit()


def test_correlation_detail(tmp_path):
    app, c = _client(tmp_path)
    start = datetime.now(timezone.utc) - timedelta(minutes=30)
    with c:
        _seed(app, start)
        c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})
        r = c.get("/api/correlation/p1")
        assert r.status_code == 200
        body = r.json()

    nodes = {n["id"]: n for n in body["chain"]["nodes"]}
    assert nodes["shared/nas-emea"]["role"] == "root" and nodes["shared/nas-emea"]["layer"] == 3
    assert nodes["app:jenkins"]["role"] == "affected" and nodes["app:jenkins"]["layer"] == 0
    assert nodes["bitbucket/url"]["role"] == "affected"
    assert nodes["jenkins/db"]["role"] == "suspect"
    # 200 Windows build agents: a few drawn, the rest counted
    assert nodes["group:jenkins/win-build"]["hidden_hosts"] == 194
    assert sum(1 for n in nodes if n.startswith("host:jnk-win-")) == 6
    # discovered pool member of the Bitbucket VIP appears, marked as not in inventory
    assert nodes[host_node("rogue-01")]["declared"] is False
    assert any(ln["source"] == "avi" for ln in body["chain"]["links"])
    assert all(ln["from"] in nodes and ln["to"] in nodes for ln in body["chain"]["links"])

    assert [c["rank"] for c in body["candidates"]] == [1, 2]
    top = body["candidates"][0]
    assert top["id"] == "shared/nas-emea" and top["is_root"] and top["kind"] == "shared"

    kinds = [(e["kind"], e["title"]) for e in body["timeline"]]
    assert ("change", "CHG100") in kinds and ("change", "CHG-OLD") not in kinds
    assert ("host_change", "/etc/jenkins.conf") in kinds
    assert ("alert", "jenkins_api_down") in kinds and ("alert", "bitbucket_url_down") in kinds
    assert [e["at"] for e in body["timeline"]] == sorted(e["at"] for e in body["timeline"])
    assert next(e for e in body["timeline"] if e["title"] == "CHG100")["likely_trigger"] is True

    blast = {b["app"]: b for b in body["blast_radius"]}
    assert "sonarqube" in blast  # also uses the shared NAS, no alert yet
    assert "jenkins" not in blast and "bitbucket" not in blast


def test_unknown_problem_is_404(tmp_path):
    _app, c = _client(tmp_path)
    with c:
        c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})
        assert c.get("/api/correlation/nope").status_code == 404
