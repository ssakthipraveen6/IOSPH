import time
from collections.abc import Callable
from typing import Literal, TypeVar

T = TypeVar("T")


class BreakerOpen(Exception):
    """Raised when a circuit breaker is open."""


class CircuitBreaker:
    """Per-target circuit breaker."""

    def __init__(
        self,
        failures_to_open: int = 5,
        open_for_s: int = 300,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.failures_to_open = failures_to_open
        self.open_for_s = open_for_s
        self._clock = clock or time.monotonic
        self._failures = 0
        self._opened_at: float | None = None

    @property
    def state(self) -> Literal["closed", "open", "half_open"]:
        if self._opened_at is None:
            return "closed"
        if (self._clock() - self._opened_at) >= self.open_for_s:
            return "half_open"
        return "open"

    def call(self, fn: Callable[[], T]) -> T:
        st = self.state
        if st == "open":
            raise BreakerOpen("circuit breaker open")
        try:
            result = fn()
        except Exception:
            self._failures += 1
            if self._failures >= self.failures_to_open or st == "half_open":
                self._opened_at = self._clock()
            raise
        self._failures = 0
        self._opened_at = None
        return result
