from collections.abc import Callable
from dataclasses import dataclass, field
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FuturesTimeout
from datetime import date, datetime, time as dt_time, timezone
import logging
import secrets
import time
from typing import Any

import httpx
from sqlalchemy import Engine, text

from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.collect.writer import MetricWriter
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.stores.metrics import Sample

logger = logging.getLogger(__name__)


@dataclass
class JobContext:
    """Shared context passed to every worker job."""

    settings: Settings
    inventory_store: InventoryStore
    writer: MetricWriter
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metrics: Any = None
    log_store: Any = None
    engine: Engine | None = None
    breakers: BreakerRegistry = field(default_factory=BreakerRegistry)
    http_factory: Callable[[], httpx.Client] | None = None
    alert_engine: Any = None
    snow: Any = None
    notifier: Any = None
    ai: Any = None
    transport_probe: Any = None
    state: dict[str, Any] = field(default_factory=dict)

    def make_http(self) -> httpx.Client:
        if self.http_factory is not None:
            return self.http_factory()
        from sentinel.net import make_client

        return make_client(self.settings, timeout=10.0)


@dataclass
class Job:
    """Scheduled background job."""

    name: str
    every_s: int
    run: Callable[[JobContext], None]
    at_utc: dt_time | None = None
    timeout_s: float = 60.0
    phase: int = 0
    # True: runs on every worker node, also on the node that does not hold the
    # leader lock. Used for node-local work such as this VM's gateway config.
    every_node: bool = False


class LeaderLock:
    """PostgreSQL advisory lock ensuring only one worker instance runs jobs."""

    def __init__(self, engine: Engine, key: int = 7342001) -> None:
        self.engine = engine
        self.key = key
        self._conn: Any = None
        self._held = False

    @property
    def held(self) -> bool:
        return self._held

    def acquire(self) -> bool:
        if self._conn is None:
            try:
                self._conn = self.engine.connect()
            except Exception as exc:
                logger.warning("LeaderLock connect error: %s", exc)
                self._held = False
                return False
        try:
            row = self._conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": self.key}).scalar()
            self._held = bool(row)
        except Exception as exc:
            logger.warning("LeaderLock error: %s", exc)
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
            self._held = False
        return self._held

    def release(self) -> None:
        if self._conn is not None:
            try:
                self._conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": self.key})
            except Exception:
                pass
            self._conn.close()
            self._conn = None
        self._held = False


_ENGINES: dict[str, Any] = {}


def _shared_engine(settings: Settings) -> Any:
    """One engine (and connection pool) per process, not a new one every tick."""
    from sentinel.db import make_engine, pool_options

    key = settings.database_url
    if key not in _ENGINES:
        _ENGINES[key] = make_engine(settings.database_url, settings.database_password_secret, pool_options(settings))
    return _ENGINES[key]


_RESOURCES: dict[str, Any] = {}


def _worker_resources() -> dict[str, Any]:
    if _RESOURCES:
        return _RESOURCES
    from sentinel.secrets import get_secret
    from sentinel.stores.logs import ClickHouseLogStore
    from sentinel.stores.metrics import MetricsClient, victoria_auth

    settings = Settings()
    # Never load demo_inventory_dir in the worker so probes, alerts and remediation never target demo items.
    store = InventoryStore(settings.inventory_dir)
    store.reload()
    vm_auth = victoria_auth(settings)
    ch_pw = ""
    secret_ok = True
    try:
        ch_pw = get_secret(settings.clickhouse_password_secret)
    except Exception:
        # Not cached, so the next tick tries CyberArk again.
        secret_ok = not settings.clickhouse_password_secret
    res: dict[str, Any] = dict(
        settings=settings,
        store=store,
        writer=MetricWriter(settings.victoria_nodes, auth=vm_auth),
        metrics=MetricsClient(
            settings.victoria_nodes,
            auth=vm_auth,
            connect_timeout=settings.store_connect_timeout_s,
            read_timeout=settings.store_read_timeout_s,
            retry_s=settings.store_node_retry_s,
            exclude_env="stg_demo",
        ),
        log_store=ClickHouseLogStore(
            settings.clickhouse_nodes,
            username=settings.clickhouse_read_user,
            password=ch_pw,
            connect_timeout=settings.store_connect_timeout_s,
            read_timeout=settings.store_read_timeout_s,
            retry_s=settings.store_node_retry_s,
            stored_columns=settings.logs_stored_columns,
        ),
    )
    if secret_ok:
        _RESOURCES.update(res)
    return res


class Scheduler:
    """Runs due jobs when the leader lock is held."""

    def __init__(
        self,
        jobs: list[Job],
        lock: Any,
        ctx_factory: Callable[[], JobContext] | None = None,
        clock: Callable[[], float] | None = None,
        jitter_pct: float = 0.0,
        rand: Callable[[], float] | None = None,
    ) -> None:
        self.jobs = jobs
        # Final plan C3: spread interval jobs so 40 jobs do not all fire on the same tick.
        # Up to jitter_pct of the interval is ADDED (a job never runs more often than set),
        # and the first run is delayed by up to the same share. Daily (at_utc), phased
        # (status -> alerts -> correlate) and every-node jobs keep exact timing.
        self.jitter_pct = max(0.0, min(float(jitter_pct), 100.0)) / 100.0
        self._rand = rand or (lambda: secrets.randbelow(1_000_001) / 1_000_000.0)
        self._gap: dict[str, float] = {}
        self._first_due: dict[str, float] = {}
        self.lock = lock
        self._ctx_factory = ctx_factory or self._default_ctx
        self._clock = clock or time.monotonic
        self.last_run: dict[str, float] = {}
        self.last_run_date: dict[str, date] = {}
        self.failures: dict[str, int] = {j.name: 0 for j in jobs}
        self._alert_engine: Any = None
        self._state: dict[str, Any] = {}
        # One pool for the life of the worker. A job that runs past its timeout keeps
        # its thread, but the tick no longer waits for it, and the job is not started
        # again until that run has finished (counted in sentinel_job_overruns_total).
        self._pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="sentinel-job")
        self._inflight: dict[str, Future] = {}
        self.overruns: dict[str, int] = {j.name: 0 for j in jobs}
        # Seconds the last finished run of each job took (sentinel_job_duration_seconds).
        self.durations: dict[str, float] = {}

    def _jitters(self, job: Job) -> bool:
        return self.jitter_pct > 0 and job.at_utc is None and job.phase == 0 and not job.every_node

    def _run_timed(self, job: Job, ctx: JobContext) -> None:
        started = time.monotonic()
        try:
            job.run(ctx)
        finally:
            self.durations[job.name] = time.monotonic() - started

    @staticmethod
    def _default_ctx() -> JobContext:
        """A fresh context per tick that reuses the same clients.

        Settings, the inventory and the HTTP clients for VictoriaMetrics and
        ClickHouse are built once per process. Building them every tick (every
        10 s) opened new connection pools that were never closed, and re-read
        the inventory each time; the reload_inventory job already reloads it.
        """
        res = _worker_resources()
        return JobContext(
            settings=res["settings"],
            inventory_store=res["store"],
            writer=res["writer"],
            metrics=res["metrics"],
            log_store=res["log_store"],
            engine=_shared_engine(res["settings"]),
        )

    def tick(self) -> None:
        leader = bool(self.lock.acquire())
        if not leader and not any(j.every_node for j in self.jobs):
            return
        now_mono = self._clock()
        ctx = self._ctx_factory()
        ctx.state = self._state  # detectors and miners keep their memory between ticks
        if ctx.engine is not None:
            from sqlalchemy.orm import Session
            from sentinel.switches import switches_for

            with Session(ctx.engine) as s:
                ctx.state["switches"] = switches_for(s, ctx.inventory_store.current, ctx.now)
        elif "switches" not in ctx.state:
            from sentinel.switches import Switches

            ctx.state["switches"] = Switches({}, {}, ctx.inventory_store.current, ctx.now)
        if ctx.alert_engine is None and ctx.metrics is not None:
            if self._alert_engine is None:
                from sentinel.alerts.engine import AlertEngine

                self._alert_engine = AlertEngine([], ctx.metrics)
            ctx.alert_engine = self._alert_engine
        telemetry: list[Sample] = []

        due_jobs: list[Job] = []
        sw = ctx.state.get("switches")
        for job in self.jobs:
            if not job.every_node and (not leader or not self.lock.held):
                continue
            if job.at_utc is not None:
                if ctx.now.time() < job.at_utc or self.last_run_date.get(job.name) == ctx.now.date():
                    continue
                self.last_run_date[job.name] = ctx.now.date()
            else:
                prev = self.last_run.get(job.name)
                jitter = self._jitters(job)
                if prev is None and jitter:
                    first = self._first_due.setdefault(job.name, now_mono + job.every_s * self.jitter_pct * self._rand())
                    if now_mono < first:
                        continue
                elif prev is not None and (now_mono - prev) < self._gap.get(job.name, job.every_s):
                    continue
                if jitter:
                    self._gap[job.name] = job.every_s * (1.0 + self.jitter_pct * self._rand())
            running = self._inflight.get(job.name)
            if running is not None and not running.done():
                self.overruns[job.name] = self.overruns.get(job.name, 0) + 1
                logger.warning("Job %s skipped: its previous run is still going", job.name)
                telemetry.append(
                    Sample(
                        labels={"job": job.name},
                        value=float(self.overruns[job.name]),
                        at=ctx.now,
                        name="sentinel_job_overruns_total",
                    )
                )
                continue
            self.last_run[job.name] = now_mono
            if sw is not None and not sw.is_on("job", job.name):
                telemetry.append(
                    Sample(
                        labels={"job": job.name, "state": "disabled"},
                        value=float(ctx.now.timestamp()),
                        at=ctx.now,
                        name="sentinel_job_last_run",
                    )
                )
                continue
            due_jobs.append(job)

        if due_jobs:
            phases: dict[int, list[Job]] = {}
            for j in due_jobs:
                phases.setdefault(j.phase, []).append(j)
            for p in sorted(phases):
                started = self._clock()
                futures: dict[Future, Job] = {}
                for job in phases[p]:
                    fut = self._pool.submit(self._run_timed, job, ctx)
                    self._inflight[job.name] = fut
                    futures[fut] = job
                for fut, job in futures.items():
                    # Each job's timeout counts from when its phase started, not from
                    # when the previous job in the list finished.
                    remaining = max(0.0, job.timeout_s - (self._clock() - started))
                    try:
                        fut.result(timeout=remaining)
                    except FuturesTimeout:
                        self.failures[job.name] = self.failures.get(job.name, 0) + 1
                        logger.error("Job %s timed out after %.1fs", job.name, job.timeout_s)
                    except Exception as exc:
                        self.failures[job.name] = self.failures.get(job.name, 0) + 1
                        logger.exception("Job %s failed: %s", job.name, exc)

                    telemetry.append(
                        Sample(
                            labels={"job": job.name},
                            value=float(ctx.now.timestamp()),
                            at=ctx.now,
                            name="sentinel_job_last_run_seconds",
                        )
                    )
                    telemetry.append(
                        Sample(
                            labels={"job": job.name},
                            value=float(self.failures.get(job.name, 0)),
                            at=ctx.now,
                            name="sentinel_job_failures_total",
                        )
                    )
                    if fut.done() and job.name in self.durations:
                        telemetry.append(
                            Sample(
                                labels={"job": job.name},
                                value=round(self.durations[job.name], 3),
                                at=ctx.now,
                                name="sentinel_job_duration_seconds",
                            )
                        )

        if telemetry:
            ctx.writer.write(telemetry)


def main() -> None:
    from sentinel.db import make_engine, pool_options
    from sentinel.jobs.registry import default_jobs
    from sentinel.logging_setup import configure_logging
    from sentinel.main import StartupError, check_startup
    from sentinel.secrets import configure_secrets

    settings = Settings()
    configure_logging("worker", log_dir=settings.log_dir)
    problems = check_startup(settings)
    if problems and settings.environment == "prod":
        raise StartupError("; ".join(problems))
    engine = make_engine(settings.database_url, settings.database_password_secret, pool_options(settings))

    def _audit_secret(name: str) -> None:
        from sqlalchemy.orm import Session
        from sentinel.audit import record

        with Session(engine) as s:
            record(s, "worker", "secret.fetch", name, {})

    configure_secrets(settings, on_audit=_audit_secret)
    from sentinel.packs.jenkins.agents import configure as _jenkins_tuning

    _jenkins_tuning(settings)
    sched = Scheduler(default_jobs(settings), LeaderLock(engine), jitter_pct=settings.poll_jitter_pct)
    while True:
        sched.tick()
        time.sleep(10)


if __name__ == "__main__":
    main()
