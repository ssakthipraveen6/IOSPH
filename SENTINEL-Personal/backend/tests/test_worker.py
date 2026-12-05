import os
import pytest
from sqlalchemy import create_engine

from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.worker import Job, JobContext, LeaderLock, Scheduler
from sentinel.jobs.registry import default_jobs


def fake_ctx():
    return JobContext(
        settings=Settings(),
        inventory_store=InventoryStore(os.devnull),
        writer=MetricWriter([]),
    )


class FakeLock:
    def __init__(self, held: bool = True):
        self._held = held

    @property
    def held(self) -> bool:
        return self._held

    def acquire(self) -> bool:
        return self._held


@pytest.fixture
def pg_engine():
    dsn = os.environ.get("SENTINEL_TEST_PG")
    if not dsn:
        pytest.skip("SENTINEL_TEST_PG not set")
    return create_engine(dsn)


def test_only_lock_holder_runs_jobs(pg_engine):
    calls = 0

    def run(_ctx):
        nonlocal calls
        calls += 1

    job = Job("j1", 60, run)
    a = Scheduler([job], LeaderLock(pg_engine))
    b = Scheduler([job], LeaderLock(pg_engine))
    a.tick()
    b.tick()
    assert calls == 1


def test_only_one_runs_with_fake_lock():
    calls = 0

    def run(_ctx):
        nonlocal calls
        calls += 1

    job = Job("j1", 60, run)
    a = Scheduler([job], FakeLock(held=True), ctx_factory=fake_ctx)
    b = Scheduler([job], FakeLock(held=False), ctx_factory=fake_ctx)
    a.tick()
    b.tick()
    assert calls == 1


def test_failed_job_counted_and_others_still_run():
    ran = []

    def bad(_ctx):
        raise RuntimeError("boom")

    def good(_ctx):
        ran.append("ok")

    s = Scheduler([Job("bad", 60, bad), Job("good", 60, good)], FakeLock(held=True), ctx_factory=fake_ctx)
    s.tick()
    assert ran == ["ok"]
    assert s.failures["bad"] == 1


def test_lock_lost_stops_jobs():
    calls = 0

    def run(_ctx):
        nonlocal calls
        calls += 1

    lock = FakeLock(held=True)
    t = [0.0]
    s = Scheduler([Job("j1", 10, run)], lock, ctx_factory=fake_ctx, clock=lambda: t[0])
    s.tick()
    assert calls == 1
    lock._held = False
    t[0] += 20
    s.tick()
    assert calls == 1


def test_default_jobs_registered():
    names = {j.name for j in default_jobs()}
    assert {
        "poll_avi",
        "check_urls",
        "poll_nas",
        "run_checks",
        "evaluate_status",
        "archive_logs",
        "reload_inventory",
    } <= names
