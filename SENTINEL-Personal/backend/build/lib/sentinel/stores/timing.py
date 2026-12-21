from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
import threading


@dataclass
class StoreTiming:
    """Per-request accumulator for VictoriaMetrics and ClickHouse timing."""

    vm_ms: float = 0.0
    vm_calls: int = 0
    ch_ms: float = 0.0
    ch_calls: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add_vm(self, ms: float) -> None:
        with self._lock:
            self.vm_ms += ms
            self.vm_calls += 1

    def add_ch(self, ms: float) -> None:
        with self._lock:
            self.ch_ms += ms
            self.ch_calls += 1

    def snapshot(self) -> tuple[float, int, float, int]:
        with self._lock:
            return self.vm_ms, self.vm_calls, self.ch_ms, self.ch_calls


store_timing_var: ContextVar[StoreTiming | None] = ContextVar("store_timing", default=None)
