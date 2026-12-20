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


def invalidate_view_cache(prefixes: tuple[str, ...] | None = None) -> None:
    """Clear cached GET responses (all keys when ``prefixes`` is None, else matching URL paths)."""
    with _LOCK:
        if not prefixes:
            _CACHE.clear()
            return
        to_drop = [k for k in _CACHE if any(str(k[2]).startswith(p) for p in prefixes)]
        for k in to_drop:
            _CACHE.pop(k, None)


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


# Final plan F2 (Q11 server part): after a successful write, drop the cached GET answers the
# write makes out of date, so the next page load shows it at once (not after the TTL).
# Each API process has its own cache; the other VM sees the change when its TTL ends.
WRITE_INVALIDATES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("/api/inbox/", ("/api/inbox", "/api/alerts", "/api/estate", "/api/apps")),
    ("/api/problems/", ("/api/problems", "/api/correlation", "/api/estate")),
    ("/api/approvals/", ("/api/approvals", "/api/actions")),
    ("/api/actions/", ("/api/approvals", "/api/actions")),
    ("/api/maintenance", ("/api/maintenance", "/api/changes", "/api/estate", "/api/apps", "/api/health")),
    ("/api/subscriptions", ("/api/subscriptions",)),
    ("/api/renewals/", ("/api/renewals", "/api/licences", "/api/risks")),
)


def prefixes_for_write(method: str, path: str) -> tuple[str, ...]:
    if method.upper() not in ("POST", "PUT", "PATCH", "DELETE"):
        return ()
    out: list[str] = []
    for start, prefixes in WRITE_INVALIDATES:
        if path == start.rstrip("/") or path.startswith(start):
            out.extend(p for p in prefixes if p not in out)
    return tuple(out)


class CacheInvalidationMiddleware:
    """Pure ASGI middleware: clear the matching view-cache keys after a 2xx write."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        prefixes = prefixes_for_write(scope.get("method", "GET"), scope.get("path", ""))
        if not prefixes:
            await self.app(scope, receive, send)
            return
        status = {"code": 0}

        async def send_wrapper(message: dict) -> None:
            if message.get("type") == "http.response.start":
                status["code"] = int(message.get("status", 0))
                if 200 <= status["code"] < 300:
                    # Before the body goes out, so a client that reloads at once sees fresh data.
                    invalidate_view_cache(prefixes)
            await send(message)

        await self.app(scope, receive, send_wrapper)
