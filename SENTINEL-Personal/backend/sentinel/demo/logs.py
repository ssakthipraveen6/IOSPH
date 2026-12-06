"""In-process deterministic log generator for the stg_demo environment."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import zlib

from sentinel.envscope import current_env
from sentinel.inventory.loader import InventoryStore
from sentinel.stores.logs import LEVEL_CANONICAL, LEVEL_ORDER, CountRow, LogLine, LogQuery, LogStore, PatternCount

_SAMPLE_MESSAGES = [
    ("INFO", "Request completed in 42ms status=200"),
    ("INFO", "Scheduled background sync finished cleanly"),
    ("WARN", "Connection pool nearing capacity (82% used)"),
    ("WARN", "Upstream response slow: 1420ms timeout threshold=1500ms"),
    ("ERROR", "java.lang.OutOfMemoryError: Java heap space while processing build queue"),
    ("ERROR", "Connection refused to database replica; retrying in 5s"),
    ("ERROR", "HTTP 502 Bad Gateway from upstream pool member"),
    ("WARN", "OOMKilled pod demo-jenkins-web-0 restarted by kubelet"),
]


class DemoLogStore:
    """Generates deterministic log lines on demand for inventory-demo/ components."""

    def __init__(self, demo_inventory_dir: Path) -> None:
        self._dir = demo_inventory_dir
        self._inv = None

    def _inventory(self):
        if self._inv is None:
            store = InventoryStore(self._dir, default_env="stg_demo")
            store.reload()
            self._inv = store.everything
        return self._inv

    def _generate_all(self, q: LogQuery) -> list[LogLine]:
        inv = self._inventory()
        start = q.start.astimezone(timezone.utc)
        end = q.end.astimezone(timezone.utc)
        if end < start:
            return []
        # Cap scan window to 24h so wide queries stay fast.
        if (end - start) > timedelta(hours=24):
            start = end - timedelta(hours=24)

        step_s = 120  # 30 lines per component per hour
        start_tick = int(start.timestamp()) // step_s * step_s
        end_tick = int(end.timestamp()) // step_s * step_s

        min_idx = 0
        if q.min_level:
            canon = LEVEL_CANONICAL.get(q.min_level.upper())
            if canon in LEVEL_ORDER:
                min_idx = LEVEL_ORDER.index(canon)

        comp_filter = set(q.components) if q.components is not None else None
        text_lower = q.text.lower() if q.text else None

        lines: list[LogLine] = []
        for cid, comp in inv.components.items():
            app_id = cid.split("/", 1)[0]
            if q.app and app_id != q.app:
                continue
            if q.component and cid != q.component:
                continue
            if comp_filter is not None and cid not in comp_filter:
                continue
            host = comp.hosts[0] if comp.hosts else f"{app_id}-01"
            if q.host and host != q.host:
                continue

            for tick in range(end_tick, start_tick - 1, -step_s):
                at = datetime.fromtimestamp(tick, tz=timezone.utc)
                if at < start or at > end:
                    continue
                idx = zlib.crc32(f"{cid}:{tick}".encode("utf-8")) % len(_SAMPLE_MESSAGES)
                lvl, msg = _SAMPLE_MESSAGES[idx]
                if LEVEL_ORDER.index(lvl) < min_idx:
                    continue
                if text_lower and text_lower not in msg.lower():
                    continue
                lines.append(
                    LogLine(
                        at=at,
                        app=app_id,
                        component=cid,
                        host=host,
                        level=lvl,
                        message=msg,
                        attributes={"namespace": app_id, "workload": f"{app_id}-web"},
                    )
                )
        lines.sort(key=lambda l: l.at, reverse=True)
        return lines

    def search(self, q: LogQuery) -> list[LogLine]:
        return self._generate_all(q)[: q.limit]

    def volume(self, q: LogQuery, step_seconds: int) -> list[tuple[datetime, int]]:
        step = max(1, int(step_seconds))
        counts: Counter[int] = Counter()
        for line in self._generate_all(q):
            bucket = int(line.at.timestamp()) // step * step
            counts[bucket] += 1
        return [(datetime.fromtimestamp(b, tz=timezone.utc), n) for b, n in sorted(counts.items())]

    def facets(self, q: LogQuery, top: int = 10) -> dict[str, list[tuple[str, int]]]:
        lines = self._generate_all(q)
        return {
            "app": Counter(l.app for l in lines if l.app).most_common(top),
            "component": Counter(l.component for l in lines if l.component).most_common(top),
            "host": Counter(l.host for l in lines if l.host).most_common(top),
            "level": Counter(l.level.upper() for l in lines if l.level).most_common(top),
        }

    def pattern_counts(
        self, q: LogQuery, patterns: dict[str, str], since_short: datetime
    ) -> dict[str, PatternCount]:
        if not patterns:
            return {}
        lines = self._generate_all(q)
        out: dict[str, PatternCount] = {}
        for pid, regex in patterns.items():
            rx = re.compile(regex)
            matched = [l for l in lines if rx.search(l.message)]
            out[pid] = PatternCount(
                count_15m=sum(1 for l in matched if l.at >= since_short),
                count_24h=len(matched),
                first_seen=min((l.at for l in matched), default=None),
                last_seen=max((l.at for l in matched), default=None),
            )
        return out

    def counts(self, q: LogQuery, by: list[str], step_seconds: int = 300) -> list[CountRow]:
        lines = self._generate_all(q)
        step = max(60, int(step_seconds))
        buckets: dict[tuple[int, tuple[str, ...]], list[int]] = {}
        for ln in lines:
            b_ts = int(ln.at.timestamp()) // step * step
            key = tuple(
                ln.app if k == "app" else ln.component if k == "component" else ln.host if k == "host" else ""
                for k in by
                if k in ("app", "component", "host")
            )
            acc = buckets.setdefault((b_ts, key), [0, 0])
            acc[0] += 1
            if ln.level.upper() in ("ERROR", "FATAL", "CRITICAL"):
                acc[1] += 1
        out: list[CountRow] = []
        for (b_ts, key), (tot, err) in sorted(buckets.items()):
            out.append(CountRow(bucket=datetime.fromtimestamp(b_ts, tz=timezone.utc), key=key, total=tot, errors=err))
        return out


class EnvRoutedLogStore:
    """Routes log queries to DemoLogStore in stg_demo and the real LogStore otherwise."""

    def __init__(self, real: LogStore, demo: LogStore) -> None:
        self._real = real
        self._demo = demo

    def _target(self) -> LogStore:
        return self._demo if current_env.get() == "stg_demo" else self._real

    def search(self, q: LogQuery) -> list[LogLine]:
        return self._target().search(q)

    def volume(self, q: LogQuery, step_seconds: int) -> list[tuple[datetime, int]]:
        return self._target().volume(q, step_seconds)

    def facets(self, q: LogQuery, top: int = 10) -> dict[str, list[tuple[str, int]]]:
        return self._target().facets(q, top=top)

    def pattern_counts(
        self, q: LogQuery, patterns: dict[str, str], since_short: datetime
    ) -> dict[str, PatternCount]:
        return self._target().pattern_counts(q, patterns, since_short)

    def counts(self, q: LogQuery, by: list[str], step_seconds: int = 300) -> list[CountRow]:
        return self._target().counts(q, by, step_seconds=step_seconds)
