"""Per-user API rate limit (final plan C4).

Pure ASGI middleware. Each signed-in user (keyed by a hash of the session cookie,
or the client address when there is no cookie) gets one token bucket per endpoint
group:

* ``heavy``: log search, log volume/facets/patterns, log query, Excel upload and
  report preview. Rate ``api_rate_heavy_per_s``.
* ``interactive``: every other ``/api/`` call. Rate ``api_rate_interactive_per_s``.

Both rates are divided by ``api_workers`` because every uvicorn worker keeps its own
buckets. A bucket holds ``BURST_SECONDS`` worth of tokens so a page that fires a few
calls at once is never refused. Over the limit the answer is ``429`` with
``Retry-After`` and the standard error body ``{error, detail, request_id}``.

Not limited: health, ingest (machine traffic from the gateway and webhooks), sign-in
(it has its own limit in PostgreSQL) and anything outside ``/api/``.
"""
from __future__ import annotations

import hashlib
import json
import math
import threading
from typing import Any

from sentinel.api.guardrails import TokenBucket
from sentinel.auth.session import SESSION_COOKIE
from sentinel.logging_setup import request_id_var

BURST_SECONDS = 5
MAX_KEYS = 20_000

_EXEMPT_PREFIXES = (
    "/api/health",
    "/api/ingest",
    "/api/auth/",
    "/api/bootstrap",
)
_HEAVY_EXACT = {
    "/api/logs",
    "/api/logs/query",
    "/api/logs/volume",
    "/api/logs/facets",
    "/api/logs/patterns",
    "/api/excel-dashboards/upload",
    "/api/reports/preview",
}


def endpoint_group(path: str) -> str | None:
    """``heavy``, ``interactive`` or ``None`` (not limited)."""
    if not (path == "/api" or path.startswith("/api/")):
        return None
    if any(path.startswith(p) for p in _EXEMPT_PREFIXES):
        return None
    p = path.rstrip("/") or path
    return "heavy" if p in _HEAVY_EXACT else "interactive"


def _cookie_value(headers: list[tuple[bytes, bytes]], name: str) -> str | None:
    for key, value in headers:
        if key.lower() != b"cookie":
            continue
        for part in value.decode("latin-1").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name and v:
                return v
    return None


class RateLimiter:
    """Holds the buckets. Thread safe; one instance per worker process."""

    def __init__(self, interactive_per_s: float, heavy_per_s: float, workers: int = 1) -> None:
        w = max(1, int(workers or 1))
        self.rates = {
            "interactive": max(0.1, float(interactive_per_s) / w),
            "heavy": max(0.1, float(heavy_per_s) / w),
        }
        self._buckets: dict[tuple[str, str], TokenBucket] = {}
        self._lock = threading.Lock()

    def allow(self, who: str, group: str, *, now: float | None = None) -> bool:
        key = (who, group)
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                if len(self._buckets) >= MAX_KEYS:
                    # Simple bound on memory: start again rather than grow forever.
                    self._buckets.clear()
                rate = self.rates[group]
                bucket = TokenBucket(rate, capacity=max(2.0, rate * BURST_SECONDS))
                self._buckets[key] = bucket
        return bucket.allow(now=now)

    def retry_after_s(self, group: str) -> int:
        return max(1, math.ceil(1.0 / self.rates[group]))


class RateLimitMiddleware:
    def __init__(self, app: Any, settings: Any) -> None:
        self.app = app
        self.enabled = bool(getattr(settings, "api_rate_limit_enabled", True))
        self.limiter = RateLimiter(
            getattr(settings, "api_rate_interactive_per_s", 20),
            getattr(settings, "api_rate_heavy_per_s", 2),
            getattr(settings, "api_workers", 1),
        )

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if not self.enabled or scope.get("type") != "http" or scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return
        group = endpoint_group(scope.get("path", ""))
        if group is None:
            await self.app(scope, receive, send)
            return
        cookie = _cookie_value(list(scope.get("headers") or []), SESSION_COOKIE)
        if cookie:
            who = "s:" + hashlib.sha256(cookie.encode("utf-8")).hexdigest()[:24]
        else:
            client = scope.get("client") or ("unknown", 0)
            who = "ip:" + str(client[0])
        if self.limiter.allow(who, group):
            await self.app(scope, receive, send)
            return
        retry = self.limiter.retry_after_s(group)
        body = json.dumps(
            {
                "error": "rate_limited",
                "detail": f"Too many requests. Wait {retry} s and try again.",
                "request_id": request_id_var.get(),
            }
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"retry-after", str(retry).encode("latin-1")),
                    (b"content-length", str(len(body)).encode("latin-1")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
