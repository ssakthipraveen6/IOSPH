"""In-process deterministic metrics client for the stg_demo environment."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import time

from sentinel.demo.catalog import CATALOG, DEMO_ENV, generate_all
from sentinel.inventory.loader import InventoryStore
from sentinel.stores.metrics import Sample, Series

_AGG_RE = re.compile(
    r"^(sum|avg|min|max|count)\s*(?:by\s*\(([^)]*)\)\s*)?\((.+)\)(?:\s*by\s*\(([^)]*)\))?$",
    re.IGNORECASE,
)
_RATE_RE = re.compile(
    r"^(?:rate|increase|irate|avg_over_time|max_over_time|min_over_time|sum_over_time)\s*\(\s*(.+?)(?:\[[^\]]+\])?\s*\)$",
    re.IGNORECASE,
)
_HIST_RE = re.compile(r"^histogram_quantile\s*\(\s*[\d.]+\s*,\s*(.+)\)$", re.IGNORECASE)
_SELECTOR_RE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{([^}]*)\})?$")
_MATCHER_RE = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)\s*(=~|!=|!~|=)\s*"([^"]*)"')


def _parse_query(
    query: str,
) -> tuple[str | None, list[tuple[str, str, str]], str | None, list[str] | None]:
    """Extract (metric_name, label_matchers, agg_fn, group_by_labels) from simple PromQL queries.

    Only the outermost aggregation counts: ``max by (host) (avg by (host, cpu) (x))`` groups by host.
    """
    q = query.strip()
    agg_fn: str | None = None
    by: list[str] | None = None
    for _ in range(4):
        m = _AGG_RE.match(q)
        if m:
            if agg_fn is None:
                agg_fn = m.group(1).lower()
                labels = m.group(2) if m.group(2) is not None else m.group(4)
                if labels is not None:
                    by = [x.strip() for x in labels.split(",") if x.strip()]
            q = m.group(3).strip()
            continue
        m = _HIST_RE.match(q)
        if m:
            q = m.group(1).strip()
            continue
        m = _RATE_RE.match(q)
        if m:
            q = m.group(1).strip()
            continue
        break

    # Strip simple trailing arithmetic like `* 100` or `/ 1024`
    q = re.split(r"\s+[*/+\-]\s+", q, maxsplit=1)[0].strip()
    # Strip trailing [5m] range selector if bare
    q = re.sub(r"\[[^\]]+\]$", "", q).strip()

    matchers: list[tuple[str, str, str]] = []
    sm = _SELECTOR_RE.match(q)
    if sm:
        name = sm.group(1)
        if sm.group(2):
            matchers.extend(_MATCHER_RE.findall(sm.group(2)))
        return name, matchers, agg_fn, by

    if q.startswith("{") and q.endswith("}"):
        matchers.extend(_MATCHER_RE.findall(q[1:-1]))
        name_val = next((v for k, op, v in matchers if k == "__name__" and op == "="), None)
        # Keep __name__=~"..." matchers: _select checks them against the sample name.
        return name_val, [m for m in matchers if not (m[0] == "__name__" and m[1] == "=")], agg_fn, by

    return None, matchers, agg_fn, by


def _select(samples: list[Sample], name: str | None, matchers: list[tuple[str, str, str]]) -> list[Sample]:
    return [
        s
        for s in samples
        if (name is None or s.name == name) and _matches_labels({**s.labels, "__name__": s.name}, matchers)
    ]


def _parse_extra_filters(extra_filters: list[str] | None) -> list[list[tuple[str, str, str]]]:
    """One matcher group per filter. Like VictoriaMetrics extra_filters[], a series passes if ANY group matches."""
    return [_MATCHER_RE.findall(raw) for raw in extra_filters or []]


def _in_any(labels: dict[str, str], groups: list[list[tuple[str, str, str]]]) -> bool:
    return not groups or any(_matches_labels(labels, g) for g in groups)


def _matches_labels(labels: dict[str, str], matchers: list[tuple[str, str, str]]) -> bool:
    for key, op, val in matchers:
        actual = labels.get(key, "")
        if op == "=" and actual != val:
            return False
        if op == "!=" and actual == val:
            return False
        if op == "=~":
            try:
                if not re.fullmatch(val, actual):
                    return False
            except re.error:
                return False
        if op == "!~":
            try:
                if re.fullmatch(val, actual):
                    return False
            except re.error:
                return False
    return True


_AGG_FNS = {
    "sum": sum,
    "avg": lambda v: sum(v) / len(v),
    "min": min,
    "max": max,
    "count": lambda v: float(len(v)),
}


def _aggregate_samples(samples: list[Sample], agg_fn: str | None, by: list[str] | None = None) -> list[Sample]:
    """Aggregate like PromQL: one output sample per distinct value of the ``by`` labels."""
    fn = _AGG_FNS.get(agg_fn or "")
    if fn is None or not samples:
        return samples
    groups: dict[tuple[tuple[str, str], ...], list[Sample]] = defaultdict(list)
    for s in samples:
        key = tuple((k, s.labels[k]) for k in (by or []) if k in s.labels)
        groups[key].append(s)
    out = []
    for key, members in groups.items():
        labels = dict(key) or {"sentinel_env": DEMO_ENV}
        first = members[0]
        out.append(Sample(name=first.name, labels=labels, value=round(fn([m.value for m in members]), 4), at=first.at))
    return out


def _branches(query: str) -> list[str]:
    """Split ``a or b`` at the top level (outside brackets and quotes)."""
    parts, depth, quote, start = [], 0, False, 0
    for i, ch in enumerate(query):
        if ch == '"':
            quote = not quote
        elif not quote and ch in "({[":
            depth += 1
        elif not quote and ch in ")}]":
            depth -= 1
        elif not quote and depth == 0 and query[i:i + 4] == " or ":
            parts.append(query[start:i])
            start = i + 4
    parts.append(query[start:])
    return [p.strip() for p in parts if p.strip()]


_SCALE_ONE_MINUS_RE = re.compile(r"^([\d.]+)\s*\*\s*\(\s*1\s*-\s*(.+)\)$", re.DOTALL)
_TIMES_K_RE = re.compile(r"^(.+?)\s*\*\s*([\d.]+)$", re.DOTALL)
# Demo counters have no history, so rate() of CPU idle seconds reads the idle gauge instead
# (both mean "fraction of time idle"). Keeps the Hosts CPU column realistic in DEMO.
_RATE_STANDINS = {"system_cpu_time(_seconds_total)?": "system_cpu_utilization(_ratio)?"}


def _evaluate(samples: list[Sample], query: str, extra: list[list[tuple[str, str, str]]]) -> list[Sample]:
    """Evaluate the small PromQL subset SENTINEL's own views send."""
    if extra:
        samples = [s for s in samples if _in_any(s.labels, extra)]
        extra = []
    q = query.strip()
    m = _SCALE_ONE_MINUS_RE.match(q)
    if m:  # `100 * (1 - X)`, e.g. CPU busy % from the idle fraction
        k = float(m.group(1))
        return [
            Sample(name=s.name, labels=s.labels, value=round(k * (1.0 - s.value), 4), at=s.at)
            for s in _evaluate(samples, m.group(2), extra)
        ]
    m = _TIMES_K_RE.match(q)
    if m:  # `X * 100`, e.g. a 0-1 ratio shown as a percent
        k = float(m.group(2))
        return [
            Sample(name=s.name, labels=s.labels, value=round(k * s.value, 4), at=s.at)
            for s in _evaluate(samples, m.group(1), extra)
        ]
    if "rate(" in q:
        for counter, gauge in _RATE_STANDINS.items():
            q = q.replace(counter, gauge)
    for branch in _branches(q):  # `a or b`: the first branch that has data wins
        name, q_matchers, agg_fn, by = _parse_query(branch)
        out = _aggregate_samples(_select(samples, name, q_matchers), agg_fn, by)
        if out:
            return out
    return []


_RATE_WINDOW_S = 300
_RATE_FN_RE = re.compile(r"\b(?:rate|irate)\s*\(")


def _needs_rate(query: str) -> bool:
    """rate() over a demo counter: the CPU idle counter has a gauge stand-in, others need a real diff."""
    return bool(_RATE_FN_RE.search(query)) and not any(c in query for c in _RATE_STANDINS)


class DemoMetricsClient:
    """Simulated VictoriaMetrics-compatible client backed by sentinel.demo.catalog."""

    def __init__(self, demo_inventory_dir: Path, cache_ttl_s: float = 20.0) -> None:
        self._dir = Path(demo_inventory_dir)
        self._inv = None
        self._cache_ttl_s = cache_ttl_s
        self._cached_at: float = 0.0
        self._cached_samples: list[Sample] = []
        self._step_cache: dict[int, list[Sample]] = {}

    @property
    def urls(self) -> list[str]:
        return ["demo://in-process"]

    @property
    def _auth(self):
        return None

    def _inventory(self):
        if self._inv is None:
            store = InventoryStore(self._dir, default_env=DEMO_ENV)
            store.reload()
            self._inv = store.everything
        return self._inv

    def _snapshot(self, at: datetime | None = None) -> list[Sample]:
        if at is None:
            now_mono = time.monotonic()
            if self._cached_samples and (now_mono - self._cached_at) < self._cache_ttl_s:
                return self._cached_samples
            t = datetime.now(timezone.utc)
            samples = generate_all(self._inventory(), t, now=t)
            self._cached_samples = samples
            self._cached_at = now_mono
            return samples
        return generate_all(self._inventory(), at, now=at)

    def _samples_at(self, t: datetime, now: datetime | None = None) -> list[Sample]:
        bucket = int(t.timestamp()) // 60
        cached = self._step_cache.get(bucket)
        if cached is not None:
            return cached
        samples = generate_all(self._inventory(), t, now=now or t)
        if len(self._step_cache) >= 64:
            self._step_cache.clear()
        self._step_cache[bucket] = samples
        return samples

    def _eval_at(self, query: str, t: datetime | None, now: datetime | None, extra: list) -> list[Sample]:
        """Evaluate at time t (None = cached now). Counters under rate() get a real per-second rate."""
        samples = self._snapshot() if t is None else self._samples_at(t, now=now or t)
        cur = _evaluate(samples, query, extra)
        if not _needs_rate(query):
            return cur
        t0 = (t or datetime.now(timezone.utc)) - timedelta(seconds=_RATE_WINDOW_S)
        before = {
            tuple(sorted(s.labels.items())): s.value
            for s in _evaluate(self._samples_at(t0, now=now or t0), query, extra)
        }
        return [
            Sample(
                name=s.name,
                labels=s.labels,
                value=round(max(0.0, s.value - before.get(tuple(sorted(s.labels.items())), s.value)) / _RATE_WINDOW_S, 4),
                at=s.at,
            )
            for s in cur
        ]

    def instant(self, query: str, extra_filters: list[str] | None = None) -> list[Sample]:
        return self._eval_at(query, None, None, _parse_extra_filters(extra_filters))

    def instant_by_name(
        self,
        names: list[str],
        extra_filters: list[str] | None = None,
    ) -> dict[str, list[Sample]]:
        wanted = set(names)
        groups = _parse_extra_filters(extra_filters)
        out: dict[str, list[Sample]] = {n: [] for n in names}
        for s in self._snapshot():
            if s.name in wanted and _in_any(s.labels, groups):
                out[s.name].append(s)
        return out

    def range(
        self,
        query: str,
        start: datetime,
        end: datetime,
        step_seconds: int,
        extra_filters: list[str] | None = None,
    ) -> list[Series]:
        extra = _parse_extra_filters(extra_filters)
        start_utc = start.astimezone(timezone.utc)
        end_utc = end.astimezone(timezone.utc)
        if end_utc <= start_utc:
            return []

        step = max(60, int(step_seconds))
        total_steps = int((end_utc - start_utc).total_seconds() // step) + 1
        if total_steps > 24:
            step = max(60, int((end_utc - start_utc).total_seconds() // 24))

        buckets: dict[tuple[tuple[str, str], ...], list[tuple[datetime, float]]] = defaultdict(list)
        cur = start_utc
        while cur <= end_utc:
            step_samples = self._eval_at(query, cur, end_utc, extra)
            for s in step_samples:
                key = tuple(sorted(s.labels.items()))
                buckets[key].append((cur, s.value))
            cur += timedelta(seconds=step)

        return [Series(labels=dict(k), points=pts) for k, pts in buckets.items()]

    def metric_names(self, extra_filters: list[str] | None = None) -> list[str]:
        return sorted(CATALOG.keys())

    def names(self, prefix: str = "") -> list[str]:
        return [n for n in sorted(CATALOG.keys()) if n.startswith(prefix)]

    def _get(self, path: str, params: dict | None = None) -> dict:
        if "status/tsdb" in path:
            samples = self._snapshot()
            return {
                "status": "success",
                "data": {
                    "totalSeries": len(samples),
                    "totalLabelValuePairs": len(samples) * 4,
                    "seriesCountByMetricName": [],
                },
            }
        return {"status": "success", "data": {}}
