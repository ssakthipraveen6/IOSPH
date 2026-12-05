import time

from fastapi.testclient import TestClient

from sentinel.auth.session import SESSION_COOKIE, sign_session
from sentinel.inventory.loader import InventoryStore
from sentinel.main import create_app
from sentinel.stores.metrics import Sample
from sentinel.worker import Job, JobContext, Scheduler
from tools.make_inventory import generate_inventory


class AlwaysLock:
    held = True

    def acquire(self) -> bool:
        return True


class CountingMetrics:
    def __init__(self):
        self.calls = 0

    def write(self, samples):
        pass

    def instant(self, query: str) -> list[Sample]:
        self.calls += 1
        return []

    def range(self, query: str, start, end, step: str = "1h") -> list[Sample]:
        return []


def test_scheduler_runs_jobs_in_parallel():
    from sentinel.config import Settings
    from sentinel.collect.writer import MetricWriter

    def slow_job(_ctx):
        time.sleep(0.15)

    jobs = [Job(name=f"j{i}", every_s=60, run=slow_job, timeout_s=5.0) for i in range(6)]
    sched = Scheduler(
        jobs,
        AlwaysLock(),
        ctx_factory=lambda: JobContext(
            settings=Settings(),
            inventory_store=InventoryStore(Settings().inventory_dir),
            writer=MetricWriter([]),
        ),
    )
    t0 = time.perf_counter()
    sched.tick()
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.6, f"Expected parallel execution under 0.6s, got {elapsed:.2f}s"


def test_2000_host_inventory_and_hosts_pagination_and_cache(tmp_path, monkeypatch):
    inv_dir = tmp_path / "inv"
    generate_inventory(inv_dir, hosts_count=2000)

    t0 = time.perf_counter()
    store = InventoryStore(inv_dir)
    res = store.reload()
    assert not res.errors
    assert len(res.inventory.components) >= 200
    assert (time.perf_counter() - t0) < 2.0

    monkeypatch.setenv("SENTINEL_DATABASE_URL", f"sqlite:///{tmp_path}/scale.db")
    monkeypatch.setenv("SENTINEL_INVENTORY_DIR", str(inv_dir))
    app = create_app()
    cm = CountingMetrics()
    app.state.metrics = cm

    from datetime import datetime, timezone

    client = TestClient(app)
    cookie = sign_session(
        {
            "username": "admin@example.com",
            "display_name": "Admin",
            "role": "admin",
            "groups": ["sentinel-admins"],
            "checked_at": datetime.now(timezone.utc).isoformat(),
        },
        app.state.settings.session_secret,
    )
    client.cookies.set(SESSION_COOKIE, cookie)

    p1 = client.get("/api/hosts?limit=50&cursor=0").json()
    assert len(p1["hosts"]) == 50
    assert p1["next_cursor"] == 50
    first_calls = cm.calls

    p2 = client.get("/api/hosts?limit=50&cursor=50").json()
    assert len(p2["hosts"]) == 50
    assert cm.calls == first_calls  # served from 15s cache
