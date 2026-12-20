"""Final plan C3: job jitter, bounded parallel polling, one backoff helper."""
from datetime import time as dt_time
import os
from pathlib import Path
import re
import threading
import time

from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.jobs.common import bounded_map
from sentinel.worker import Job, JobContext, Scheduler


class FakeLock:
    held = True

    def acquire(self) -> bool:
        return True


def _ctx() -> JobContext:
    return JobContext(settings=Settings(), inventory_store=InventoryStore(os.devnull), writer=MetricWriter([]))


def _runs(sched: Scheduler, clock: list[float], until: float, step: float = 10.0) -> dict[str, list[float]]:
    ran: dict[str, list[float]] = {}
    for job in sched.jobs:
        orig = job.run

        def wrapped(ctx, _n=job.name, _o=orig):
            ran.setdefault(_n, []).append(clock[0])
            _o(ctx)

        job.run = wrapped
    while clock[0] <= until:
        sched.tick()
        clock[0] += step
    return ran


def test_no_jitter_keeps_exact_timing():
    clock = [0.0]
    s = Scheduler([Job("a", 60, lambda _c: None)], FakeLock(), ctx_factory=_ctx, clock=lambda: clock[0])
    ran = _runs(s, clock, 180)
    assert ran["a"] == [0.0, 60.0, 120.0, 180.0]


def test_jitter_delays_first_run_and_only_lengthens_gaps():
    clock = [0.0]
    s = Scheduler(
        [Job("a", 60, lambda _c: None)], FakeLock(), ctx_factory=_ctx, clock=lambda: clock[0],
        jitter_pct=20, rand=lambda: 1.0,
    )
    ran = _runs(s, clock, 400)["a"]
    assert ran[0] == 20.0  # first run waits 20 % of 60 s = 12 s, so the tick at 20 s
    gaps = [b - a for a, b in zip(ran, ran[1:])]
    assert all(72.0 <= g <= 80.0 for g in gaps), gaps  # never shorter than 60 * 1.2


def test_jitter_bounds_with_random_values():
    s = Scheduler([Job("a", 60, lambda _c: None)], FakeLock(), ctx_factory=_ctx, jitter_pct=20)
    for _ in range(500):
        v = s._rand()
        assert 0.0 <= v <= 1.0


def test_daily_phased_and_every_node_jobs_are_not_jittered():
    s = Scheduler([], FakeLock(), ctx_factory=_ctx, jitter_pct=20)
    assert s._jitters(Job("poll", 60, lambda _c: None))
    assert not s._jitters(Job("daily", 86400, lambda _c: None, at_utc=dt_time(2, 0)))
    assert not s._jitters(Job("alerts", 60, lambda _c: None, phase=2))
    assert not s._jitters(Job("gw", 60, lambda _c: None, every_node=True))


def test_bounded_map_never_exceeds_limit_and_keeps_order():
    lock = threading.Lock()
    live = [0]
    peak = [0]

    def fn(i: int) -> int:
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.01)
        with lock:
            live[0] -= 1
        return i * 2

    out = bounded_map(list(range(50)), fn, 4)
    assert out == [i * 2 for i in range(50)]
    assert 1 < peak[0] <= 4


def test_bounded_map_passes_context_variables():
    import contextvars

    var: contextvars.ContextVar[str] = contextvars.ContextVar("v", default="unset")
    var.set("set-by-job")
    assert bounded_map([1, 2, 3], lambda _i: var.get(), 3) == ["set-by-job"] * 3


def test_slow_app_does_not_hold_up_the_others(monkeypatch, tmp_path):
    import sentinel.jobs.registry as reg

    apps = tmp_path / "apps"
    apps.mkdir()
    for name in ("slow", "fast1", "fast2"):
        (apps / f"{name}.yaml").write_text(
            f"schema: 2\napp: {name}\nname: {name}\nowner_group: platform\nsnow_ci: CI-{name}\npack: {name}\nenabled: true\n"
            f"components:\n  - id: url\n    kind: url\n    name: {name}\n    owner_group: platform\n"
            f"    hosts: [\"https://{name}.corp.test\"]\n",
            encoding="utf-8",
        )

    class Pack:
        def __init__(self, name: str) -> None:
            self.name = name

        def poll(self, app, http, secret):
            if self.name == "slow":
                time.sleep(0.6)
            from sentinel.stores.metrics import Sample
            from datetime import datetime, timezone

            return [Sample({"sentinel_app": app.id}, 1.0, datetime.now(timezone.utc), "pack_up")]

    monkeypatch.setattr(reg, "pack_for", lambda n: Pack(n))
    monkeypatch.setattr(reg, "_app_not_set_up", lambda app, s: False)
    import sentinel.packs.endpoints as ep

    monkeypatch.setattr(ep, "app_version", lambda *a, **k: {})
    monkeypatch.setattr(ep, "app_licence", lambda *a, **k: None)
    monkeypatch.setattr(ep, "app_counts", lambda *a, **k: {})
    written: list = []

    class W:
        def write(self, samples):
            written.extend(samples)

    store = InventoryStore(tmp_path)
    assert store.reload().errors == []
    ctx = JobContext(settings=Settings(pack_poll_workers=3), inventory_store=store, writer=W())
    t0 = time.monotonic()
    reg._poll_packs(ctx)
    took = time.monotonic() - t0
    assert sorted(s.labels["sentinel_app"] for s in written if s.name == "pack_up") == ["fast1", "fast2", "slow"]
    assert took < 1.0  # in parallel: about 0.6 s, not the sum


def test_one_backoff_helper():
    """No hand-written backoff tables: retries use breaker.retry_delay_with_jitter."""
    root = Path(__file__).resolve().parents[1] / "sentinel"
    offenders = []
    for p in root.rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        if re.search(r"backoffs\s*=\s*\(", text):
            offenders.append(str(p))
    assert offenders == []
    from sentinel.itsm import servicenow

    assert "retry_delay_with_jitter" in Path(servicenow.__file__).read_text(encoding="utf-8")


def test_gateway_config_scrapes_its_own_metrics(tmp_path):
    import yaml

    from sentinel.collect.gateway_config import render_gateway_config
    from sentinel.inventory.loader import Inventory

    doc = yaml.safe_load(render_gateway_config(Inventory(), Settings(site="site2")))
    scrape = doc["receivers"]["prometheus/self"]["config"]["scrape_configs"][0]
    assert scrape["static_configs"][0]["targets"] == ["127.0.0.1:8888"]
    attrs = {a["key"]: a["value"] for a in doc["processors"]["resource/self"]["attributes"]}
    assert attrs["sentinel.role"] == "gateway" and attrs["site"] == "site2"
    pipe = doc["service"]["pipelines"]["metrics/self"]
    assert pipe["receivers"] == ["prometheus/self"]
    assert "resource/self" in pipe["processors"]
    assert all(e.startswith("prometheusremotewrite/") for e in pipe["exporters"])


def test_gateway_rows_from_self_metrics():
    from datetime import datetime, timezone

    from sentinel.api.platform import GATEWAY_QUERIES, _gateway_rows
    from sentinel.stores.metrics import Sample, StoreUnavailable

    now = datetime.now(timezone.utc)

    def s(site: str, v: float) -> Sample:
        return Sample({"site": site}, v, now, "x")

    assert all('sentinel_role="gateway"' in q for q in GATEWAY_QUERIES.values())
    rows = _gateway_rows({
        "gw:queue": [s("site1", 10), s("site2", 9000)],
        "gw:capacity": [s("site1", 10000), s("site2", 10000)],
        "gw:failed": [s("site1", 0.5)],
        "gw:refused": StoreUnavailable("down"),
    })
    by = {r["site"]: r for r in rows}
    assert by["site1"]["state"] == "warning"  # failed sends
    assert by["site2"]["state"] == "warning"  # queue 90 % full
    assert by["site2"]["failed_per_s"] is None
    assert _gateway_rows({}) == []
