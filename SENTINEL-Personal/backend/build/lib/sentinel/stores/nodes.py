from __future__ import annotations

from collections.abc import Callable
import threading
import time


class NodePool:
    """Node order for failover: healthy nodes first, and a node that failed is skipped
    for retry_s seconds instead of making every request wait for it again."""

    def __init__(
        self,
        urls: list[str],
        retry_s: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
        all_dead_cooldown_s: float = 0.0,
    ) -> None:
        self._urls = list(urls)
        self._retry_s = retry_s
        self._clock = clock
        self._all_dead_cooldown_s = all_dead_cooldown_s
        self._last_all_dead_probe: float = -1e12
        self._lock = threading.Lock()
        self._dead_until: dict[str, float] = {}

    def ordered(self) -> list[str]:
        """Return healthy nodes in configured order (including expired dead ones).

        If every node is marked dead, return only the one whose retry time ends soonest
        so a request fails after one connect timeout rather than N. When
        ``all_dead_cooldown_s > 0``, returns ``[]`` between cooldown probes.
        """
        if not self._urls:
            return []
        now = self._clock()
        with self._lock:
            healthy = [u for u in self._urls if self._dead_until.get(u, -1.0) <= now]
            if healthy:
                return healthy
            if self._all_dead_cooldown_s > 0 and (now - self._last_all_dead_probe) < self._all_dead_cooldown_s:
                return []
            self._last_all_dead_probe = now
            soonest = min(self._urls, key=lambda u: self._dead_until.get(u, 0.0))
            return [soonest]

    def mark_ok(self, url: str) -> None:
        with self._lock:
            self._dead_until.pop(url, None)

    def mark_failed(self, url: str) -> None:
        deadline = self._clock() + self._retry_s
        with self._lock:
            self._dead_until[url] = deadline
