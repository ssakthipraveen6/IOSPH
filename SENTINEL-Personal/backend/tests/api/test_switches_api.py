"""API tests for /api/switches and /api/ui-config."""
from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.main import create_app


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        groups = ["sentinel-admins"] if username == "admin" else ["sentinel-viewers"]
        return DirectoryUser(username=username, display_name=username, email="", groups=groups)


def _setup_app(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    (apps_dir / "jenkins.yaml").write_text(
        """
schema: 2
app: jenkins
name: Jenkins
owner_group: devops
snow_ci: CI-JNK
components:
  - id: web
    kind: url
    name: Web
    owner_group: devops
    hosts: ["https://jenkins.local"]
node_groups:
  - id: win-build
    name: Win Build
    role: build_agent
    expected_count: 200
    owner_group: devops
signals:
  queue_length:
    enabled: false
    reason: disabled in git
""",
        encoding="utf-8",
    )
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    return TestClient(create_app(settings, directory=_FakeDir()))


def test_switches_api_role_check_and_audit(tmp_path):
    c = _setup_app(tmp_path)

    # Viewer can read /api/switches but cannot PUT
    c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})
    csrf_v = c.cookies.get("sentinel_csrf", "")
    r = c.get("/api/switches")
    assert r.status_code == 200
    tree = r.json()
    assert "views" in tree
    assert "collectors" in tree
    assert "jobs" in tree
    assert "correlation_rules" in tree
    assert "jenkins" in tree["apps"]
    assert tree["apps"]["jenkins"]["signals"][0]["locked_by_yaml"] is True

    r_put_v = c.put(
        "/api/switches/view/kubernetes",
        json={"on": False, "reason": "no permission"},
        headers={"X-CSRF-Token": csrf_v},
    )
    assert r_put_v.status_code == 403

    # Admin can switch off a view with reason
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    csrf_a = c.cookies.get("sentinel_csrf", "")

    # Switching off without reason fails
    r_no_reason = c.put(
        "/api/switches/view/kubernetes",
        json={"on": False, "reason": ""},
        headers={"X-CSRF-Token": csrf_a},
    )
    assert r_no_reason.status_code == 400

    r_off = c.put(
        "/api/switches/view/kubernetes",
        json={"on": False, "reason": "no k8s in staging"},
        headers={"X-CSRF-Token": csrf_a},
    )
    assert r_off.status_code == 200

    # /api/ui-config reports kubernetes in views_off
    ui_cfg = c.get("/api/ui-config").json()
    assert "kubernetes" in ui_cfg["views_off"]
    assert ui_cfg["views_off_detail"]["kubernetes"]["by"] == "admin"
    assert ui_cfg["views_off_detail"]["kubernetes"]["reason"] == "no k8s in staging"

    # Audit row written
    events = c.get("/api/audit?limit=10").json()["events"]
    assert any(e["action"] == "switch.set" and e["target"] == "view:kubernetes" for e in events)

    # Admin cannot override YAML-locked signal
    r_yaml = c.put(
        "/api/switches/signal/jenkins/queue_length",
        json={"on": True, "reason": "try"},
        headers={"X-CSRF-Token": csrf_a},
    )
    assert r_yaml.status_code == 409
