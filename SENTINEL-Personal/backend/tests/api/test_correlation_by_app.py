from datetime import datetime, timezone

from sentinel.correlate.engine import ProblemRow
from tests.api.test_env_toggle import PROD, _app
from tests.api.test_validation2_fixes import _auth_client


def test_correlation_by_app_role_classification(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    with app.state.session_factory() as session:
        session.add(
            ProblemRow(
                id="prob-art-nas",
                status="open",
                root="artifactory/nas",
                layer="storage",
                confidence=0.92,
                started_at=datetime.now(timezone.utc),
                affected_apps=["artifactory", "jenkins"],
                at_risk_apps=["bitbucket"],
                affected_components=["artifactory/nas", "jenkins/controller-1"],
                folded_alerts=4,
            )
        )
        session.commit()

    client = _auth_client(app)

    art = client.get("/api/correlation/by-app/artifactory", headers=PROD).json()
    assert art["role"] == "root"
    assert art["status"] == "critical"
    assert art["problems"][0]["role"] == "root"

    jnk = client.get("/api/correlation/by-app/jenkins", headers=PROD).json()
    assert jnk["role"] == "affected"
    assert jnk["status"] == "critical"

    bb = client.get("/api/correlation/by-app/bitbucket", headers=PROD).json()
    assert bb["role"] == "at_risk"
    assert bb["status"] == "warning"
    assert len(bb["linked_apps"]) > 0
