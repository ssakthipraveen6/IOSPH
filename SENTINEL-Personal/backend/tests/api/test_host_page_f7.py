"""Host page (F7): store calls run together, one failure blanks only its panel, disks skip pseudo file systems."""
import threading
import time
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.main import create_app
from sentinel.config import Settings
from sentinel.stores.logs import LogLine, LogQuery
from sentinel.stores.metrics import Sample, StoreUnavailable

NOW = datetime.now(timezone.utc)


class FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-admins"])


class Metrics:
    def __init__(self, fail_mem: bool = False):
        self.fail_mem = fail_mem
        self.exprs: list[str] = []
        self.active = 0
        self.peak = 0
        self._lock = threading.Lock()

    def instant(self, expr: str):
        with self._lock:
            self.exprs.append(expr)
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            if 'host_name="h1"' in expr:
                time.sleep(0.05)
            if "system_memory_utilization" in expr and 'host_name="h1"' in expr:
                if self.fail_mem:
                    raise StoreUnavailable("mem query failed")
                return [Sample(labels={"host_name": "h1", "state": "used"}, value=0.5, at=NOW)]
            if "system_filesystem_utilization" in expr and 'host_name="h1"' in expr:
                return [Sample(labels={"host_name": "h1", "mountpoint": "/"}, value=0.42, at=NOW)]
            if "system_cpu_utilization" in expr and 'host_name="h1"' in expr:
                return [
                    Sample(labels={"host_name": "h1", "cpu": "cpu0", "state": "user"}, value=0.2, at=NOW),
                    Sample(labels={"host_name": "h1", "cpu": "cpu1", "state": "user"}, value=0.4, at=NOW),
                ]
            if "system_network_io" in expr:
                return [Sample(labels={}, value=1234.5, at=NOW)]
            return []
        finally:
            with self._lock:
                self.active -= 1

    def range(self, *a, **k):
        return []


class Logs:
    def search(self, q: LogQuery):
        assert q.host == "h1"
        time.sleep(0.05)
        yield LogLine(at=NOW, level="ERROR", message="boom", app="a1", component="api", host="h1", attributes={})


def _client(tmp_path, metrics):
    apps = tmp_path / "apps"
    apps.mkdir()
    (apps / "a1.yaml").write_text(
        "app: a1\nname: A1\nenvironment: staging\ncomponents:\n  - id: api\n    kind: service\n    hosts: [h1]\n",
        encoding="utf-8",
    )
    app = create_app(
        Settings(environment="staging", inventory_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 'h.db'}"),
        directory=FakeDir(),
        metrics=metrics,
        log_store=Logs(),
    )
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin1", "password": "pw"})
    return c


def test_host_page_calls_run_together_and_disks_skip_pseudo_fs(tmp_path):
    m = Metrics()
    body = _client(tmp_path, m).get("/api/hosts/h1").json()
    assert body["cpu_pct"] == 30.0
    assert body["memory"] == {"used_pct": 50.0}
    assert body["disks"] == [{"mount": "/", "used_pct": 42.0}]
    assert body["network"] == {"bytes_per_sec": 1234.5}
    assert [line["message"] for line in body["logs"]] == ["boom"]
    disk_q = next(e for e in m.exprs if "system_filesystem_utilization" in e and 'host_name="h1"' in e)
    assert 'type!~"tmpfs|devtmpfs|squashfs' in disk_q and 'mode!="ro"' in disk_q
    assert m.peak >= 2, "host page metrics queries should run at the same time"


def test_one_failed_query_blanks_only_its_panel(tmp_path):
    body = _client(tmp_path, Metrics(fail_mem=True)).get("/api/hosts/h1").json()
    assert body["memory"] == {}
    assert body["cpu_pct"] == 30.0
    assert body["disks"] == [{"mount": "/", "used_pct": 42.0}]
    assert body["logs"][0]["message"] == "boom"
