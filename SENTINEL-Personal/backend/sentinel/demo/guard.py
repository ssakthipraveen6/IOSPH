"""Isolation guards keeping stg_demo metrics, logs, rows and actions away from real work."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any, TypeVar

from sentinel.envscope import current_env
from sentinel.stores.metrics import Sample, Series

T = TypeVar("T")
DEMO_ENV = "stg_demo"


class DemoActionBlocked(RuntimeError):
    """Raised when a remediation action or ITSM call targets a demo item."""


def is_demo_id(value: str | None) -> bool:
    if not value:
        return False
    low = value.lower()
    return low.startswith("demo-") or "/demo-" in low


def hide_demo(rows: Iterable[T], key: Callable[[T], str | None]) -> list[T]:
    """Keep only demo-* rows in stg_demo, and drop all demo-* rows in PROD/STG."""
    is_demo = current_env.get() == DEMO_ENV
    out: list[T] = []
    for row in rows:
        k = key(row) or ""
        row_is_demo = k.lower().startswith("demo-")
        if is_demo and row_is_demo:
            out.append(row)
        elif not is_demo and not row_is_demo:
            out.append(row)
    return out


class EnvGuardedMetrics:
    """Proxy around MetricsClient that enforces sentinel_env isolation on unscoped queries."""

    def __init__(self, inner: Any, demo_metrics: Any = None) -> None:
        self._inner = inner
        self._demo_metrics = demo_metrics

    @property
    def _auth(self):
        return getattr(self._inner, "_auth", None)

    @property
    def urls(self):
        return getattr(self._inner, "urls", [])

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def _env_filters(self, extra_filters: list[str] | None) -> list[str]:
        if extra_filters:
            return extra_filters
        if current_env.get() == DEMO_ENV:
            return [f'{{sentinel_env="{DEMO_ENV}"}}']
        return [f'{{sentinel_env!="{DEMO_ENV}"}}']

    def _target(self) -> Any:
        if current_env.get() == DEMO_ENV and self._demo_metrics is not None:
            return self._demo_metrics
        return self._inner

    def _get(self, path: str, params: dict | None = None) -> dict:
        return self._target()._get(path, params)

    def names(self, prefix: str = "") -> list[str]:
        target = self._target()
        fn = getattr(target, "names", None)
        if callable(fn):
            return fn(prefix)
        return self.metric_names()

    def instant(self, query: str, extra_filters: list[str] | None = None) -> list[Sample]:
        target = self._target()
        try:
            return target.instant(query, extra_filters=self._env_filters(extra_filters))
        except TypeError:
            return target.instant(query)

    def instant_by_name(self, names: list[str], extra_filters: list[str] | None = None) -> dict[str, list[Sample]]:
        target = self._target()
        fn = getattr(target, "instant_by_name", None)
        if callable(fn):
            try:
                return fn(names, extra_filters=self._env_filters(extra_filters))
            except TypeError:
                return fn(names)
        return {n: self.instant(n, extra_filters=extra_filters) for n in names}

    def range(
        self,
        query: str,
        start: datetime,
        end: datetime,
        step_seconds: int,
        extra_filters: list[str] | None = None,
    ) -> list[Series]:
        target = self._target()
        try:
            return target.range(query, start, end, step_seconds, extra_filters=self._env_filters(extra_filters))
        except TypeError:
            return target.range(query, start, end, step_seconds)

    def metric_names(self, extra_filters: list[str] | None = None) -> list[str]:
        target = self._target()
        try:
            return target.metric_names(extra_filters=self._env_filters(extra_filters))
        except TypeError:
            return target.metric_names()
