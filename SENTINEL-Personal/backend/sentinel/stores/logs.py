from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import threading
import time
from typing import Any, Protocol

import clickhouse_connect

from sentinel.stores.metrics import StoreUnavailable
from sentinel.stores.nodes import NodePool
from sentinel.stores.timing import store_timing_var

LEVEL_ORDER = ["TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL"]
LEVEL_CANONICAL = {
    "TRACE": "TRACE",
    "DEBUG": "DEBUG",
    "INFO": "INFO",
    "WARN": "WARN",
    "WARNING": "WARN",
    "ERR": "ERROR",
    "ERROR": "ERROR",
    "FATAL": "FATAL",
    "CRITICAL": "FATAL",
}
LEVEL_SYNONYMS = {
    "TRACE": ["TRACE"],
    "DEBUG": ["DEBUG"],
    "INFO": ["INFO"],
    "WARN": ["WARN", "WARNING"],
    "ERROR": ["ERR", "ERROR"],
    "FATAL": ["FATAL", "CRITICAL"],
}


def _utc(value: Any) -> Any:
    """ClickHouse returns naive datetimes (server time, UTC); callers compare with aware ones."""
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return value


@dataclass
class LogQuery:
    """Parameters for searching otel_logs."""

    start: datetime
    end: datetime
    app: str | None = None
    component: str | None = None
    host: str | None = None
    min_level: str | None = None
    text: str | None = None
    limit: int = 200
    # Only these components (the PROD/STAG toggle's environment). None = no limit.
    components: list[str] | None = None


@dataclass
class LogLine:
    """A single log record returned from ClickHouse."""

    at: datetime
    app: str
    component: str
    host: str
    level: str
    message: str
    attributes: dict[str, Any]


@dataclass
class PatternCount:
    """Aggregated counts and timestamps for one regex pattern."""

    count_15m: int
    count_24h: int
    first_seen: datetime | None
    last_seen: datetime | None


@dataclass(frozen=True)
class CountRow:
    """Bucketed total and error counts grouped by resource dimensions."""

    bucket: datetime
    key: tuple[str, ...]
    total: int
    errors: int


class LogStore(Protocol):
    """Protocol for searching stored logs."""

    def search(self, q: LogQuery) -> list[LogLine]: ...

    def volume(self, q: LogQuery, step_seconds: int) -> list[tuple[datetime, int]]: ...

    def facets(self, q: LogQuery, top: int = 10) -> dict[str, list[tuple[str, int]]]: ...

    def pattern_counts(
        self, q: LogQuery, patterns: dict[str, str], since_short: datetime
    ) -> dict[str, PatternCount]: ...


def build_where(q: LogQuery) -> tuple[str, dict[str, Any]]:
    """The WHERE clause and parameters shared by search, volume and facets."""
    clauses = ["Timestamp >= {start:DateTime64(3)}", "Timestamp <= {end:DateTime64(3)}"]
    params: dict[str, Any] = {
        "start": q.start,
        "end": q.end,
        "limit": q.limit,
    }

    if q.components is not None:
        clauses.append("ResourceAttributes['sentinel.component'] IN {scope_components:Array(String)}")
        params["scope_components"] = list(q.components)

    if q.app is not None:
        clauses.append("ResourceAttributes['sentinel.app'] = {app:String}")
        params["app"] = q.app

    if q.component is not None:
        clauses.append("ResourceAttributes['sentinel.component'] = {component:String}")
        params["component"] = q.component

    if q.host is not None:
        clauses.append("ResourceAttributes['host.name'] = {host:String}")
        params["host"] = q.host

    if q.min_level is not None:
        canon = LEVEL_CANONICAL.get(q.min_level.upper())
        if canon is not None and canon in LEVEL_ORDER:
            allowed: list[str] = []
            for lvl in LEVEL_ORDER[LEVEL_ORDER.index(canon) :]:
                allowed.extend(LEVEL_SYNONYMS[lvl])
            clauses.append("upper(SeverityText) IN {levels:Array(String)}")
            params["levels"] = allowed

    if q.text is not None:
        clauses.append("positionCaseInsensitive(Body, {text:String}) > 0")
        params["text"] = q.text

    return " AND ".join(clauses), params


def build_search_sql(q: LogQuery, database: str = "sentinel") -> tuple[str, dict[str, Any]]:
    """Build a parameterised ClickHouse SQL query against otel_logs."""
    where, params = build_where(q)
    sql = (
        f"SELECT Timestamp, SeverityText, Body, ResourceAttributes, LogAttributes "
        f"FROM {database}.otel_logs "
        f"WHERE {where} "
        f"ORDER BY Timestamp DESC "
        f"LIMIT {{limit:UInt32}}"
    )
    return sql, params


class ClickHouseLogStore:
    """ClickHouse implementation of LogStore querying otel_logs with node failover."""

    def __init__(
        self,
        urls: str | list[str],
        database: str = "sentinel",
        username: str = "default",
        password: str = "",
        client_factory: Callable[..., Any] | None = None,
        pool: NodePool | None = None,
        connect_timeout: float = 1.5,
        read_timeout: float = 15.0,
        retry_s: float = 30.0,
    ) -> None:
        self.urls = [urls] if isinstance(urls, str) else list(urls)
        self.url = self.urls[0] if self.urls else ""
        self.database = database
        self.username = username
        self.password = password
        self._client_factory = client_factory or clickhouse_connect.get_client
        self._pool = pool or NodePool(self.urls, retry_s=retry_s, all_dead_cooldown_s=5.0)
        self._connect_timeout = connect_timeout
        self._read_timeout = read_timeout
        self._clients: dict[str, Any] = {}
        self._clients_lock = threading.Lock()

    def _get_client(self, node_url: str) -> Any:
        with self._clients_lock:
            client = self._clients.get(node_url)
            if client is None:
                # One shared client per node; autogenerate_session_id=False keeps it thread-safe.
                client = self._client_factory(
                    dsn=node_url,
                    database=self.database,
                    username=self.username,
                    password=self.password,
                    connect_timeout=self._connect_timeout,
                    send_receive_timeout=self._read_timeout,
                    autogenerate_session_id=False,
                )
                self._clients[node_url] = client
            return client

    def _query(self, sql: str, params: dict[str, Any]) -> Any:
        t0 = time.perf_counter()
        try:
            last_exc: Exception | None = None
            for node_url in self._pool.ordered():
                try:
                    client = self._get_client(node_url)
                    result = client.query(sql, parameters=params)
                    self._pool.mark_ok(node_url)
                    return result
                except Exception as exc:
                    with self._clients_lock:
                        self._clients.pop(node_url, None)
                    self._pool.mark_failed(node_url)
                    last_exc = exc
                    continue
            raise StoreUnavailable(str(last_exc) if last_exc else "No ClickHouse nodes configured") from last_exc
        finally:
            timing = store_timing_var.get()
            if timing is not None:
                timing.add_ch((time.perf_counter() - t0) * 1000.0)

    def volume(self, q: LogQuery, step_seconds: int) -> list[tuple[datetime, int]]:
        """Number of matching lines per time bucket, oldest first."""
        where, params = build_where(q)
        params["step"] = max(1, int(step_seconds))
        sql = (
            f"SELECT toStartOfInterval(Timestamp, toIntervalSecond({{step:UInt32}})) AS bucket, count() "
            f"FROM {self.database}.otel_logs WHERE {where} GROUP BY bucket ORDER BY bucket"
        )
        return [(_utc(row[0]), int(row[1])) for row in self._query(sql, params).result_rows]

    def facets(self, q: LogQuery, top: int = 10) -> dict[str, list[tuple[str, int]]]:
        """Most common app, component, host and level among the matching lines."""
        where, params = build_where(q)
        params["top"] = top
        out: dict[str, list[tuple[str, int]]] = {}
        for name, expr in (
            ("app", "ResourceAttributes['sentinel.app']"),
            ("component", "ResourceAttributes['sentinel.component']"),
            ("host", "ResourceAttributes['host.name']"),
            ("level", "upper(SeverityText)"),
        ):
            sql = (
                f"SELECT {expr} AS v, count() AS n FROM {self.database}.otel_logs "
                f"WHERE {where} AND {expr} != '' GROUP BY v ORDER BY n DESC LIMIT {{top:UInt32}}"
            )
            out[name] = [(str(r[0]), int(r[1])) for r in self._query(sql, params).result_rows]
        return out

    def pattern_counts(
        self, q: LogQuery, patterns: dict[str, str], since_short: datetime
    ) -> dict[str, PatternCount]:
        """count_15m, count_24h, first_seen and last_seen for each regex, in one query."""
        if not patterns:
            return {}
        where, params = build_where(q)
        params["short"] = since_short
        exprs: list[str] = []
        items = list(patterns.items())
        for idx, (_pid, regex) in enumerate(items):
            p_key = f"p_{idx}"
            params[p_key] = regex
            m = f"match(Body, {{{p_key}:String}})"
            exprs.append(f"countIf({m} AND Timestamp >= {{short:DateTime64(3)}})")
            exprs.append(f"countIf({m})")
            exprs.append(f"minIf(Timestamp, {m})")
            exprs.append(f"maxIf(Timestamp, {m})")
        sql = f"SELECT {', '.join(exprs)} FROM {self.database}.otel_logs WHERE {where}"
        rows = self._query(sql, params).result_rows
        out: dict[str, PatternCount] = {}
        row = rows[0] if rows else ()
        for idx, (pid, _regex) in enumerate(items):
            base = idx * 4
            c15 = int(row[base]) if len(row) > base else 0
            c24 = int(row[base + 1]) if len(row) > base + 1 else 0
            first_seen = _utc(row[base + 2]) if c24 > 0 and len(row) > base + 2 else None
            last_seen = _utc(row[base + 3]) if c24 > 0 and len(row) > base + 3 else None
            out[pid] = PatternCount(
                count_15m=c15,
                count_24h=c24,
                first_seen=first_seen,
                last_seen=last_seen,
            )
        return out

    def counts(self, q: LogQuery, by: list[str], step_seconds: int = 300) -> list[CountRow]:
        """Return time-bucketed total and error counts grouped by ``by`` ('app', 'component', 'host')."""
        dim_map = {
            "app": "ResourceAttributes['sentinel.app']",
            "component": "ResourceAttributes['sentinel.component']",
            "host": "ResourceAttributes['host.name']",
        }
        dims = [dim_map[k] for k in by if k in dim_map]
        step = max(60, int(step_seconds))
        where, params = build_where(q)
        params["step"] = step
        bucket_expr = "toStartOfInterval(Timestamp, INTERVAL {step:Int32} SECOND) AS bucket"
        select_cols = [
            bucket_expr,
            *dims,
            "count() AS total",
            "countIf(SeverityNumber >= 17 OR upper(SeverityText) IN ('ERROR', 'FATAL', 'CRITICAL')) AS errors",
        ]
        group_cols = ["bucket", *dims]
        sql = f"SELECT {', '.join(select_cols)} FROM {self.database}.otel_logs WHERE {where} GROUP BY {', '.join(group_cols)} ORDER BY bucket ASC"
        rows = self._query(sql, params).result_rows
        out: list[CountRow] = []
        for row in rows:
            bucket = _utc(row[0])
            key = tuple(str(v or "") for v in row[1 : 1 + len(dims)])
            total = int(row[1 + len(dims)])
            errors = int(row[2 + len(dims)])
            out.append(CountRow(bucket=bucket, key=key, total=total, errors=errors))
        return out

    def search(self, q: LogQuery) -> list[LogLine]:
        sql, params = build_search_sql(q, database=self.database)
        result = self._query(sql, params)

        lines: list[LogLine] = []
        for row in result.result_rows:
            ts, severity, body, res_attrs, log_attrs = row
            res_map = dict(res_attrs or {})
            lines.append(
                LogLine(
                    at=_utc(ts),
                    app=str(res_map.get("sentinel.app", "")),
                    component=str(res_map.get("sentinel.component", "")),
                    host=str(res_map.get("host.name", "")),
                    level=str(severity or ""),
                    message=str(body or ""),
                    attributes=dict(log_attrs or {}),
                )
            )
        return lines
