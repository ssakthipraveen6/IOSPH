"""Helpers shared by the worker job modules."""
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
import contextvars
import logging
from typing import TypeVar

from sentinel.stores.metrics import Sample
from sentinel.worker import JobContext

logger = logging.getLogger(__name__)

T = TypeVar("T")
R = TypeVar("R")


def bounded_map(items: Sequence[T], fn: Callable[[T], R], limit: int, name: str = "job") -> list[R]:
    """``[fn(i) for i in items]`` with at most ``limit`` running at the same time.

    Results keep the order of ``items``. Each call runs in a copy of the caller's
    context, so context variables set by the job are seen inside ``fn``. ``fn``
    should catch its own errors; one that escapes is raised here after all calls end.
    """
    items = list(items)
    limit = max(1, int(limit or 1))
    if len(items) <= 1 or limit == 1:
        return [fn(i) for i in items]
    with ThreadPoolExecutor(max_workers=min(limit, len(items)), thread_name_prefix=name) as pool:
        futures = [pool.submit(contextvars.copy_context().run, fn, i) for i in items]
        return [f.result() for f in futures]


def _ctx_switches(ctx: JobContext):
    sw = ctx.state.get("switches")
    if sw is not None:
        return sw
    from sentinel.switches import Switches

    return Switches({}, {}, ctx.inventory_store.current, ctx.now)

def _tag_comp(samples: list[Sample], cid: str) -> list[Sample]:
    app_id = cid.split("/", 1)[0]
    for s in samples:
        s.labels["sentinel_component"] = cid
        s.labels.setdefault("sentinel_app", app_id)
    return samples

def _mark_not_configured(ctx: JobContext, job_name: str) -> None:
    ctx.writer.write(
        [
            Sample(
                labels={"job": job_name, "state": "not_configured"},
                value=1.0,
                at=ctx.now,
                name="sentinel_job_state",
            )
        ]
    )
