"""Tests for Plan 9 Task 4: Host change timeline and VIP-vs-local / shared-NAS correlation rules."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from sentinel.alerts.engine import Alert
from sentinel.auth.ldap import DirectoryUser
from sentinel.changes_store import HostChange, ingest_host_changes
from sentinel.config import Settings
from sentinel.correlate.engine import correlate
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component
from sentinel.inventory.shared import SharedItem
from sentinel.main import create_app
from sentinel.stores.logs import LogLine, LogQuery
from sentinel.switches import SwitchState, Switches


def _now() -> datetime:
    return datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


class _FakeLogs:
    def __init__(self, lines: list[LogLine]) -> None:
        self.lines = lines

    def search(self, query: LogQuery) -> list[LogLine]:
        return self.lines


def test_ingest_host_changes_drops_noise_paths():
    now = _now()
    logs = _FakeLogs(
        [
            LogLine(
                at=now - timedelta(minutes=2),
                app="jenkins",
                component="jenkins/ctl",
                host="jnk-01",
                level="INFO",
                message="file_changed",
                attributes={"event.name": "file_changed", "file.path": "/var/jenkins/config.xml", "change": "modified", "sha256_before": "a", "sha256_after": "b"},
            ),
            LogLine(
                at=now - timedelta(minutes=1),
                app="jenkins",
                component="jenkins/ctl",
                host="jnk-01",
                level="INFO",
                message="file_changed",
                attributes={"event.name": "file_changed", "file.path": "/var/jenkins/jobs/x/builds/42/log", "change": "added", "sha256_before": "", "sha256_after": "c"},
            ),
        ]
    )
    events = ingest_host_changes(logs, session=None, now=now, noise_patterns=["builds/"])
    assert len(events) == 1
    assert events[0].path == "/var/jenkins/config.xml"


def test_correlation_recent_change_vip_vs_local_and_shared_nas():
    now = _now()
    inv = Inventory(
        apps={
            "jenkins": AppFile(app="jenkins", name="Jenkins", owner_group="devops", snow_ci="CI-JNK", components=[Component(id="url", kind="url", name="UI", owner_group="devops", depends_on=["shared/nas-emea"])]),
            "bitbucket": AppFile(app="bitbucket", name="Bitbucket", owner_group="devops", snow_ci="CI-BB", components=[Component(id="url", kind="url", name="UI", owner_group="devops", depends_on=["shared/nas-emea"])]),
        },
        shared={"nas-emea": SharedItem(id="nas-emea", kind="nas_filer", name="NAS EMEA", owner_group="storage", snow_ci="CI-NAS")},
    )
    inv.components["jenkins/url"] = inv.apps["jenkins"].components[0]
    inv.components["bitbucket/url"] = inv.apps["bitbucket"].components[0]

    # 1. Recent host change + VIP slow / local fine
    al = Alert(id="a1", rule_id="r1", component_id="jenkins/url", started_at=now, ended_at=None, severity="critical")
    probs = correlate(
        [al],
        DependencyGraph(inv),
        [],
        now,
        inventory=inv,
        host_changes=[HostChange(host="jnk-01", app="jenkins", component="jenkins/url", path="/etc/jenkins.conf", change="modified", at=now - timedelta(minutes=10))],
        vip_local_stats={"jenkins/url": {"vip_p95_ms": 1200.0, "vip_baseline_ms": 200.0, "local_p95_ms": 50.0, "local_baseline_ms": 48.0}},
    )
    assert len(probs) == 1
    assert probs[0].layer == "edge"
    assert any("VIP slow" in r for r in probs[0].candidates[0].reasons)
    assert any("file change" in r for r in probs[0].candidates[0].reasons)

    # 2. Shared NAS slow across 2 apps
    probs_nas = correlate(
        [
            Alert(id="a1", rule_id="r1", component_id="jenkins/url", started_at=now, ended_at=None, severity="critical"),
            Alert(id="a2", rule_id="r2", component_id="bitbucket/url", started_at=now, ended_at=None, severity="critical"),
        ],
        DependencyGraph(inv),
        [],
        now,
        inventory=inv,
        nas_slow_shared={"nas-emea"},
    )
    assert any(p.root == "shared/nas-emea" and p.layer == "storage" for p in probs_nas)

    # 3. Rule switch off disables vip_vs_local
    sw_off = Switches({}, {"correlation_rule:vip_vs_local": SwitchState(on=False, source="admin")}, inv, now)
    probs_off = correlate(
        [al],
        DependencyGraph(inv),
        [],
        now,
        inventory=inv,
        switches=sw_off,
        vip_local_stats={"jenkins/url": {"vip_p95_ms": 1200.0, "vip_baseline_ms": 200.0, "local_p95_ms": 50.0, "local_baseline_ms": 48.0}},
    )
    assert not any("VIP slow" in r for r in probs_off[0].candidates[0].reasons)


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


def test_changes_timeline_merges_sources(tmp_path):
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=_FakeDir()))
    c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})
    r = c.get("/api/changes")
    assert r.status_code == 200
    body = r.json()
    assert "changes" in body
    assert "timeline" in body
