from collections.abc import Callable
from datetime import datetime
import threading
import time

from sentinel.collect.pollers.breaker import BreakerOpen, CircuitBreaker
from sentinel.inventory.models import Component
from sentinel.stores.metrics import Sample


class BreakerRegistry:
    """Shared registry of per-(kind, target) circuit breakers."""

    def __init__(
        self,
        failures_to_open: int = 5,
        open_for_s: int = 300,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.failures_to_open = failures_to_open
        self.open_for_s = open_for_s
        self._clock = clock or time.monotonic
        self._breakers: dict[tuple[str, str], CircuitBreaker] = {}

    def get(self, kind: str, target: str) -> CircuitBreaker:
        key = (kind, target)
        if key not in self._breakers:
            self._breakers[key] = CircuitBreaker(
                failures_to_open=self.failures_to_open,
                open_for_s=self.open_for_s,
                clock=self._clock,
            )
        return self._breakers[key]

    def run(
        self,
        kind: str,
        target: str,
        component: Component,
        now: datetime,
        fn: Callable[[], list[Sample]],
    ) -> list[Sample]:
        breaker = self.get(kind, target)
        try:
            return breaker.call(fn)
        except BreakerOpen:
            return [
                Sample(
                    labels={"sentinel_component": component.id, "target": target, "kind": kind},
                    value=1.0,
                    at=now,
                    name="poller_breaker_open",
                    reason="breaker_open",
                )
            ]


DEFAULT_BUDGETS: dict[str, int] = {
    "winrm": 10,
    "ssh": 10,
    "snmp": 4,
    "url": 20,
}


class BudgetRegistry:
    """Per-key concurrency limits using ``threading.BoundedSemaphore``."""

    def __init__(self, default_limit: int = 4, overrides: dict[str, int] | None = None) -> None:
        self._default_limit = max(1, default_limit)
        self._overrides = dict(DEFAULT_BUDGETS)
        if overrides:
            self._overrides.update(overrides)
        self._lock = threading.Lock()
        self._sems: dict[str, threading.BoundedSemaphore] = {}

    def get(self, key: str, limit: int | None = None) -> threading.BoundedSemaphore:
        with self._lock:
            if key not in self._sems:
                cap = max(1, limit if limit is not None else self._overrides.get(key, self._default_limit))
                self._sems[key] = threading.BoundedSemaphore(cap)
            return self._sems[key]
