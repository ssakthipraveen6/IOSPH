from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
import functools
import threading
import time
from typing import Any, TypeVar

from fastapi import Request

from sentinel.auth.roles import SessionUser
from sentinel.envscope import current_env

F = TypeVar("F", bound=Callable[..., Any])

_LOCK = threading.Lock()
_CACHE: OrderedDict[tuple, tuple[float, Any]] = OrderedDict()
_INFLIGHT: dict[tuple, "_Inflight"] = {}


@dataclass
class _Inflight:
    event: threading.Event
    result: Any = None
    exc: BaseException | None = None


def invalidate_view_cache() -> None:
    """Clear all cached GET responses (called on switch save or inventory reload)."""
    with _LOCK:
        _CACHE.clear()


def _extract_request_and_role(args: tuple[Any, ...], kwargs: dict[str, Any]) -> tuple[Request | None, str]:
    req: Request | None = kwargs.get("request")
    role = ""
    for val in (*args, *kwargs.values()):
        if req is None and isinstance(val, Request):
            req = val
        if not role and isinstance(val, SessionUser):
            role = val.role.value if hasattr(val.role, "value") else str(val.role)
    return req, role


def cached_view(
    ttl_s: float,
    max_entries: int = 256,
    clock: Callable[[], float] = time.monotonic,
    ignore_query: bool = False,
) -> Callable[[F], F]:
    """Decorator for read-only GET endpoints. The key is (app, env, path, sorted query string,
    user's role). It holds the response for ttl_s seconds; when many requests ask for the
    same key at once, only the first computes it and the rest wait for that result.
    The cache is cleared when the inventory reloads or a switch is saved."""

    def decorator(fn: F) -> F:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            req, role = _extract_request_and_role(args, kwargs)
            if req is None:
                return fn(*args, **kwargs)
            env = current_env.get() or ""
            query_str = "" if ignore_query else "&".join(f"{k}={v}" for k, v in sorted(req.query_params.multi_items()))
            key = (id(req.app), env, req.url.path, query_str, role)

            while True:
                now = clock()
                with _LOCK:
                    hit = _CACHE.get(key)
                    if hit is not None:
                        exp, val = hit
                        if now < exp:
                            _CACHE.move_to_end(key)
                            return val
                        _CACHE.pop(key, None)

                    inflight = _INFLIGHT.get(key)
                    if inflight is None:
                        inflight = _Inflight(event=threading.Event())
                        _INFLIGHT[key] = inflight
                        is_leader = True
                    else:
                        is_leader = False

                if not is_leader:
                    inflight.event.wait()
                    if inflight.exc is not None:
                        raise inflight.exc
                    return inflight.result

                try:
                    result = fn(*args, **kwargs)
                except BaseException as exc:
                    with _LOCK:
                        _INFLIGHT.pop(key, None)
                    inflight.exc = exc
                    inflight.event.set()
                    raise

                degraded = isinstance(result, dict) and result.get("degraded") is True
                with _LOCK:
                    _INFLIGHT.pop(key, None)
                    if not degraded:
                        _CACHE[key] = (clock() + ttl_s, result)
                        _CACHE.move_to_end(key)
                        while len(_CACHE) > max_entries:
                            _CACHE.popitem(last=False)
                inflight.result = result
                inflight.event.set()
                return result

        return wrapper  # type: ignore[return-value]

    return decorator
