"""Tests for Plan 9 Task 6: Kubernetes drilldown, PVCs, quotas, warning events, and correlation rules."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from sentinel.alerts.engine import Alert
from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.correlate.engine import correlate
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component
from sentinel.inventory.shared import SharedItem
from sentinel.main import create_app
from sentinel.stores.logs import LogLine, LogQuery
from sentinel.stores.metrics import Sample


def _now() -> datetime:
    return datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


class _FakeMetrics:
    def instant(self, query: str) -> list[Sample]:
        now = _now()
        if "kube_node_status_condition" in query:
            return [Sample(labels={"cluster": "ci-build", "node": "n1", "condition": "Ready"}, value=1.0, at=now, name="kube_node_status_condition")]
        if "kube_pod_status_phase" in query:
            return [
                Sample(labels={"cluster": "ci-build", "namespace": "jenkins", "pod": "jnk-0", "workload": "jnk", "phase": "Running"}, value=1.0, at=now, name="kube_pod_status_phase"),
                Sample(labels={"cluster": "ci-build", "namespace": "offapp", "pod": "off-0", "phase": "Failed"}, value=1.0, at=now, name="kube_pod_status_phase"),
            ]
        if "k8s_volume_used_ratio" in query or "kubelet_volume_stats_used_bytes" in query:
            return [Sample(labels={"cluster": "ci-build", "namespace": "jenkins", "persistentvolumeclaim": "jnk-pvc"}, value=0.88, at=now, name="k8s_volume_used_ratio")]
        return []


class _FakeLogs:
    def search(self, query: LogQuery) -> list[LogLine]:
        now = _now()
        return [
            LogLine(
                at=now - timedelta(minutes=2),
                app="jenkins",
                component="jenkins/k8s",
                host="n1",
                level="WARN",
                message="OOMKilled container jnk",
                attributes={"reason": "OOMKilled", "namespace": "jenkins", "workload": "jnk"},
            )
        ]


def test_k8s_three_levels_and_hides_off_app_namespace(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True)
    (apps_dir / "jenkins.yaml").write_text(
        """
schema: 2
app: jenkins
name: Jenkins
owner_group: devops
snow_ci: CI-JNK
components:
  - id: k8s
    kind: k8s_cluster
    name: CI Build
    owner_group: platform
""",
        encoding="utf-8",
    )
    (apps_dir / "offapp.yaml").write_text(
        """
schema: 2
app: offapp
name: Off App
owner_group: devops
snow_ci: CI-OFF
enabled: false
components: []
""",
        encoding="utf-8",
    )
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=_FakeDir(), metrics=_FakeMetrics(), log_store=_FakeLogs()))
    c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})

    r1 = c.get("/api/kubernetes/ci-build").json()
    ns_names = [n["namespace"] for n in r1["namespaces"]]
    assert "jenkins" in ns_names
    assert "offapp" not in ns_names
    assert r1["pvcs"][0]["pvc"] == "jnk-pvc"

    r2 = c.get("/api/kubernetes/ci-build/namespaces/jenkins").json()
    assert len(r2["pods"]) == 1

    r3 = c.get("/api/kubernetes/ci-build/namespaces/jenkins/workloads/jnk").json()
    assert r3["warning_events"][0]["reason"] == "OOMKilled"


def test_k8s_correlation_rules():
    now = _now()
    inv = Inventory(
        apps={
            "jenkins": AppFile(app="jenkins", name="Jenkins", owner_group="devops", snow_ci="CI-JNK", shared=["nas-emea"], components=[Component(id="k8s", kind="k8s_cluster", name="K8s", owner_group="platform")]),
        },
        shared={"nas-emea": SharedItem(id="nas-emea", kind="nas_filer", name="NAS EMEA", owner_group="storage", snow_ci="CI-NAS")},
    )
    inv.components["jenkins/k8s"] = inv.apps["jenkins"].components[0]
    al = Alert(id="a1", rule_id="r1", component_id="jenkins/k8s", started_at=now, ended_at=None, severity="critical")

    probs = correlate(
        [al],
        DependencyGraph(inv),
        [],
        now,
        inventory=inv,
        k8s_events=[{"namespace": "jenkins", "reason": "FailedMount", "nas_shared": "nas-emea"}],
    )
    assert probs[0].root == "shared/nas-emea"
    assert probs[0].layer == "storage"
