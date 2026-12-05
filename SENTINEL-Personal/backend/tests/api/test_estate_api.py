"""Contract and timing tests for GET /api/estate."""
from datetime import datetime, timezone
import time

from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app
from sentinel.stores.metrics import Sample


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


class _FakeMetrics:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def instant(self, query: str) -> list[Sample]:
        self.queries.append(query)
        now = datetime.now(timezone.utc)
        if query == "sentinel_component_status":
            return [
                Sample(labels={"sentinel_app": "jenkins", "sentinel_component": "jenkins/url"}, value=0.0, at=now, name=query),
            ]
        if query == "sentinel_group_members":
            return [
                Sample(labels={"sentinel_app": "jenkins", "group": "win-build", "state": "online"}, value=182.0, at=now, name=query),
            ]
        return []


def test_estate_api_contract_and_timing_for_17_apps(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True)
    for i in range(17):
        app_id = "jenkins" if i == 0 else f"app-{i:02d}"
        disabled_line = 'enabled: false\nreason: "off"\n' if i == 16 else "enabled: true\n"
        (apps_dir / f"{app_id}.yaml").write_text(
            f"""
schema: 2
app: {app_id}
name: {app_id.title()}
owner_group: devops
snow_ci: CI-{i:02d}
category: ci_cd
regions: [emea]
{disabled_line}
components:
  - id: url
    kind: url
    name: UI
    owner_group: devops
    hosts: ["https://{app_id}.example.internal"]
node_groups:
  - id: win-build
    name: Win Build
    role: build_agent
    expected_count: 200
    owner_group: devops
""",
            encoding="utf-8",
        )

    metrics = _FakeMetrics()
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=_FakeDir(), metrics=metrics))
    c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})

    t0 = time.perf_counter()
    r = c.get("/api/estate")
    elapsed = time.perf_counter() - t0

    assert r.status_code == 200
    assert elapsed < 0.5, f"/api/estate took {elapsed:.3f}s (limit 0.5s)"
    body = r.json()
    assert body["totals"]["apps"] == 17
    assert len(body["apps"]) == 17
    by_id = {a["app"]: a for a in body["apps"]}
    assert by_id["app-16"]["status"] == "disabled"
    assert by_id["jenkins"]["node_groups"][0]["online"] == 182
    assert by_id["jenkins"]["node_groups"][0]["expected"] == 200
    # Must use single queries across all apps, not 17+ per-app queries
    assert len(metrics.queries) <= 5
