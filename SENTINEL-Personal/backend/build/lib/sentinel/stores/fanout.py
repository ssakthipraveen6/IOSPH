from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait
import contextvars
from typing import TypeVar

from sentinel.stores.metrics import StoreUnavailable

T = TypeVar("T")

_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="store-fanout")


def gather(calls: dict[str, Callable[[], T]], timeout_s: float = 15.0) -> dict[str, T | StoreUnavailable]:
    """Run independent store calls at the same time. A call that fails or runs past timeout_s
    gives StoreUnavailable for that key only, so one slow query cannot blank the whole page."""
    if not calls:
        return {}
    futures: dict[str, Future[T]] = {}
    for key, fn in calls.items():
        ctx = contextvars.copy_context()
        futures[key] = _POOL.submit(ctx.run, fn)

    wait(list(futures.values()), timeout=timeout_s)

    results: dict[str, T | StoreUnavailable] = {}
    for key, fut in futures.items():
        if not fut.done():
            fut.cancel()
            results[key] = StoreUnavailable(f"Store call '{key}' timed out after {timeout_s}s")
            continue
        exc = fut.exception()
        if exc is not None:
            results[key] = exc if isinstance(exc, StoreUnavailable) else StoreUnavailable(str(exc))
        else:
            results[key] = fut.result()
    return results
