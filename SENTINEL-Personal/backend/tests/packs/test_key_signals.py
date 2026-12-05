"""Tests for Plan 8 Task 6: Key signals and crucial log patterns per app."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.inventory.models import AppFile, LogPatternOverride, SignalOverride
from sentinel.main import create_app
from sentinel.packs.base import pack_for
from sentinel.stores.logs import LogLine, LogQuery, PatternCount
from sentinel.stores.metrics import Sample, Series


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


class _FakeMetrics:
    def __init__(self, values: dict[str, float] | None = None) -> None:
        self.values = values or {}
        self.queries: list[str] = []

    def instant(self, query: str) -> list[Sample]:
        self.queries.append(query)
        now = datetime.now(timezone.utc)
        for k, v in self.values.items():
            if k in query:
                return [Sample(labels={}, value=v, at=now, name=k)]
        return []

    def range(self, query: str, start: datetime, end: datetime, step_seconds: int) -> list[Series]:
        self.queries.append(query)
        return []


class _FakeLogStore:
    def __init__(self, lines: list[LogLine]) -> None:
        self.lines = lines

    def search(self, query: LogQuery) -> list[LogLine]:
        return [l for l in self.lines if query.start <= l.at <= query.end]

    def pattern_counts(self, query: LogQuery, patterns: dict[str, str], since_short: datetime) -> dict[str, PatternCount]:
        import re

        window = self.search(query)
        out: dict[str, PatternCount] = {}
        for pid, regex in patterns.items():
            rx = re.compile(regex)
            matched = [l for l in window if rx.search(l.message)]
            out[pid] = PatternCount(
                count_15m=sum(1 for l in matched if l.at >= since_short),
                count_24h=len(matched),
                first_seen=min((l.at for l in matched), default=None),
                last_seen=max((l.at for l in matched), default=None),
            )
        return out


def test_signal_overrides_change_thresholds_and_disable():
    app = AppFile(
        app="jenkins",
        name="Jenkins",
        owner_group="devops",
        snow_ci="CI-JNK",
        signals={
            "queue_length": SignalOverride(warn=42, crit=84, pinned=True),
            "longest_queue_wait": SignalOverride(enabled=False),
        },
    )
    sigs = {s.id: s for s in pack_for("jenkins").key_signals(app)}
    assert sigs["queue_length"].warn == 42
    assert sigs["queue_length"].crit == 84
    assert sigs["queue_length"].source == "yaml"
    assert "longest_queue_wait" not in sigs


def test_api_app_key_signals_missing_data_and_log_patterns(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    (apps_dir / "jenkins.yaml").write_text(
        """
schema: 2
app: jenkins
name: Jenkins
owner_group: devops
snow_ci: CI-JNK
signals:
  longest_queue_wait:
    enabled: false
node_groups:
  - id: win-build
    name: Win Build
    role: build_agent
    expected_count: 200
    owner_group: devops
""",
        encoding="utf-8",
    )

    now = datetime.now(timezone.utc)
    metrics = _FakeMetrics({"jenkins_queue_length": 12.0})
    logs = _FakeLogStore(
        [
            LogLine(at=now - timedelta(minutes=3), app="jenkins", component="jenkins/oc-01", host="j1", level="ERROR", message="java.lang.OutOfMemoryError: Java heap space", attributes={}),
            LogLine(at=now - timedelta(hours=2), app="jenkins", component="jenkins/oc-01", host="j1", level="ERROR", message="java.lang.OutOfMemoryError: GC overhead", attributes={}),
        ]
    )
    settings = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:")
    c = TestClient(create_app(settings, directory=_FakeDir(), metrics=metrics, log_store=logs))
    c.post("/api/auth/login", json={"username": "viewer", "password": "pw"})

    r = c.get("/api/apps/jenkins/key")
    assert r.status_code == 200
    data = r.json()

    sigs = {s["id"]: s for s in data["signals"]}
    # Switched-off signal is not queried
    assert "longest_queue_wait" not in sigs
    assert not any("longest" in q for q in metrics.queries)

    # Present signal has value; missing signal is no_data
    assert sigs["queue_length"]["value"] == 12.0
    assert sigs["controller_heap_pct"]["state"] == "no_data"
    assert sigs["controller_heap_pct"]["value"] is None

    # Log pattern counts from FakeLogStore
    pats = {p["id"]: p for p in data["log_patterns"]}
    assert pats["oom"]["count_15m"] == 1
    assert pats["oom"]["count_24h"] == 2
