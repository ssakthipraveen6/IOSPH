from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
import threading
import time
from typing import Any, Protocol

import clickhouse_connect

from sentinel.stores.fanout import gather
from sentinel.stores.metrics import StoreUnavailable
from sentinel.stores.nodes import NodePool
from sentinel.stores.timing import store_timing_var

FACET_TIMEOUT_S = 10.0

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


# OTel SeverityNumber where each level starts (TRACE 1-4, DEBUG 5-8, INFO 9-12, WARN 13-16,
# ERROR 17-20, FATAL 21-24). 0 means the sender did not set it.
SEVERITY_NUMBER_MIN = {"TRACE": 1, "DEBUG": 5, "INFO": 9, "WARN": 13, "ERROR": 17, "FATAL": 21}

# One ASCII word: ClickHouse token functions refuse any separator (also - _ .) in the needle.
_ONE_WORD = re.compile(r"[A-Za-z0-9]+")
_TOKEN_SPLIT = re.compile(r"[^0-9a-z\u0080-\U0010ffff]+")


def text_match(text: str) -> tuple[str, str]:
    """How a free-text search is matched: ("word", w) for one plain word, matched as a whole word
    (uses the Body token index); ("substring", t) otherwise. Text in double quotes is always a
    substring search, so "err" also finds "error"."""
    t = text.strip()
    if len(t) >= 2 and t.startswith('"') and t.endswith('"'):
        return "substring", t[1:-1]
    if _ONE_WORD.fullmatch(t):
        return "word", t
    return "substring", t


def body_matches(body: str, text: str) -> bool:
    """The same rule as text_match, in Python (demo store)."""
    kind, value = text_match(text)
    if kind == "word":
        return value.lower() in _TOKEN_SPLIT.split(body.lower())
    return value.lower() in body.lower()


def _utc(value: Any) -> Any:
    """ClickHouse returns naive datetimes (server time, UTC); callers compare with aware ones."""
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return value


def _ceil_minute(value: datetime) -> datetime:
    """The first whole minute at or after value."""
    floor = value.replace(second=0, microsecond=0)
    return floor if floor == value else floor + timedelta(minutes=1)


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


# Final plan C1: the gateway stores when it first saw each line in this attribute
# (nanoseconds since 1970), because the ClickHouse table has no observed-time column.
OBSERVED_ATTR = "sentinel.observed_time"
REDACTED_ATTR = "sentinel.redacted"
LATE_AFTER_S = 300


def observed_at(line: "LogLine") -> datetime | None:
    """When the gateway first saw the line, or None when not recorded."""
    raw = (line.attributes or {}).get(OBSERVED_ATTR)
    if raw in (None, ""):
        return None
    try:
        ns = int(str(raw).strip())
        return datetime.fromtimestamp(ns / 1e9, tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        try:
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None


def arrival_delay_s(line: "LogLine") -> int | None:
    """Seconds between the line's own time and when it reached SENTINEL (never negative)."""
    seen = observed_at(line)
    if seen is None:
        return None
    at = line.at if line.at.tzinfo else line.at.replace(tzinfo=timezone.utc)
    return max(0, int((seen - at).total_seconds()))


def is_redacted(line: "LogLine") -> bool:
    return str((line.attributes or {}).get(REDACTED_ATTR, "")).lower() == "true"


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


# Where app, component and host live. The exporter keeps them in the ResourceAttributes map;
# infra/pre-req/03-clickhouse-rhel/sql/otel-logs-columns.sql adds plain MATERIALIZED columns
# (with skip indexes) that the store uses when SENTINEL_LOGS_STORED_COLUMNS is on.
MAP_COLUMNS = {
    "app": "ResourceAttributes['sentinel.app']",
    "component": "ResourceAttributes['sentinel.component']",
    "host": "ResourceAttributes['host.name']",
}
STORED_COLUMNS = {"app": "app", "component": "component", "host": "host"}
# 1-minute rollup from otel-logs-volume-1m.sql (sev = OTel severity band start, 0 = unknown).
VOLUME_TABLE = "otel_logs_volume_1m"


def build_where(q: LogQuery, stored: bool = False) -> tuple[str, dict[str, Any]]:
    """The WHERE clause and parameters shared by search, volume and facets.

    ``stored`` uses the plain app/component/host columns instead of the map lookups; the
    caller must have checked that the columns exist (ClickHouseLogStore.uses_stored_columns).
    """
    col = STORED_COLUMNS if stored else MAP_COLUMNS
    clauses = ["Timestamp >= {start:DateTime64(3)}", "Timestamp <= {end:DateTime64(3)}"]
    params: dict[str, Any] = {
        "start": q.start,
        "end": q.end,
        "limit": q.limit,
    }

    if q.components is not None:
        clauses.append(f"{col['component']} IN {{scope_components:Array(String)}}")
        params["scope_components"] = list(q.components)

    if q.app is not None:
        clauses.append(f"{col['app']} = {{app:String}}")
        params["app"] = q.app

    if q.component is not None:
        clauses.append(f"{col['component']} = {{component:String}}")
        params["component"] = q.component

    if q.host is not None:
        clauses.append(f"{col['host']} = {{host:String}}")
        params["host"] = q.host

    if q.min_level is not None:
        canon = LEVEL_CANONICAL.get(q.min_level.upper())
        if canon is not None and canon in LEVEL_ORDER:
            allowed: list[str] = []
            for lvl in LEVEL_ORDER[LEVEL_ORDER.index(canon) :]:
                allowed.extend(LEVEL_SYNONYMS[lvl])
            # SeverityNumber first (cheap UInt8); rows without it fall back to the text.
            clauses.append(
                "(SeverityNumber >= {min_sev:UInt8} OR (SeverityNumber = 0 AND upper(SeverityText) IN {levels:Array(String)}))"
            )
            params["levels"] = allowed
            params["min_sev"] = SEVERITY_NUMBER_MIN[canon]

    if q.text is not None:
        kind, value = text_match(q.text)
        if kind == "word":
            # Whole word; ClickHouse uses the exporter's lower(Body) tokenbf_v1 index for this.
            clauses.append("hasTokenCaseInsensitive(Body, {text:String})")
        else:
            clauses.append("positionCaseInsensitive(Body, {text:String}) > 0")
        params["text"] = value

    return " AND ".join(clauses), params


def build_search_sql(q: LogQuery, database: str = "sentinel", stored: bool = False) -> tuple[str, dict[str, Any]]:
    """Build a parameterised ClickHouse SQL query against otel_logs."""
    where, params = build_where(q, stored=stored)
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
        stored_columns: bool = False,
    ) -> None:
        self.urls = [urls] if isinstance(urls, str) else list(urls)
        self.stored_columns = stored_columns
        self._schema_lock = threading.Lock()
        self._schema: tuple[float, bool, bool] | None = None  # (checked at, columns ok, rollup ok)
        self._since: tuple[float, datetime | None] | None = None  # (checked at, rollup first minute)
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

    def query_rows(self, sql: str, parameters: dict[str, Any] | None = None) -> list[tuple[Any, ...]]:
        """Execute a raw ClickHouse SELECT query with node failover and return result_rows."""
        return list(self._query(sql, parameters or {}).result_rows)

    def query_arrow_stream(self, sql: str, parameters: dict[str, Any] | None = None):
        """Stream Arrow record batches from ClickHouse with node failover."""
        last_exc: Exception | None = None
        for node_url in self._pool.ordered():
            try:
                client = self._get_client(node_url)
                stream_ctx = client.query_arrow_stream(sql, parameters=parameters or {})
                with stream_ctx as stream:
                    for batch in stream:
                        yield batch
                self._pool.mark_ok(node_url)
                return
            except Exception as exc:
                with self._clients_lock:
                    self._clients.pop(node_url, None)
                self._pool.mark_failed(node_url)
                last_exc = exc
                continue
        raise StoreUnavailable(str(last_exc) if last_exc else "No ClickHouse nodes configured") from last_exc

    _SCHEMA_TTL_S = 600.0
    _SINCE_TTL_S = 300.0
    stored_columns = False  # class default, also for stores built without __init__ (tests)

    def schema_status(self) -> dict[str, bool]:
        """Whether the log table additions are there (checked at most every 10 minutes).

        ``columns``: app, component and host columns exist; ``rollup``: the 1-minute volume table
        exists. A failed check counts as missing, so the store falls back to the map lookups.
        """
        now = time.monotonic()
        with self._schema_lock:
            cached = self._schema
        if cached is None or now - cached[0] > self._SCHEMA_TTL_S:
            columns_ok = rollup_ok = False
            try:
                rows = self._query(
                    "SELECT table, name FROM system.columns WHERE database = {db:String} "
                    "AND ((table = 'otel_logs' AND name IN ('app', 'component', 'host')) "
                    "OR (table = {vt:String} AND name = 'lines'))",
                    {"db": self.database, "vt": VOLUME_TABLE},
                ).result_rows
                names = {(str(t), str(n)) for t, n in rows}
                columns_ok = all(("otel_logs", c) in names for c in ("app", "component", "host"))
                rollup_ok = (VOLUME_TABLE, "lines") in names
            except StoreUnavailable:
                pass
            cached = (now, columns_ok, rollup_ok)
            with self._schema_lock:
                self._schema = cached
        return {"enabled": self.stored_columns, "columns": cached[1], "rollup": cached[2]}

    def uses_stored_columns(self) -> bool:
        """Setting on and the columns exist (otherwise the map lookups, which always work)."""
        return self.stored_columns and self.schema_status()["columns"]

    def _rollup_since(self) -> datetime | None:
        """First minute in the volume rollup (None = no rollup data yet), cached 5 minutes."""
        now = time.monotonic()
        with self._schema_lock:
            cached = self._since
        if cached is None or now - cached[0] > self._SINCE_TTL_S:
            first: datetime | None = None
            try:
                rows = self._query(f"SELECT min(minute), count() FROM {self.database}.{VOLUME_TABLE}", {}).result_rows
                if rows and int(rows[0][1]) > 0:
                    first = _utc(rows[0][0])
            except StoreUnavailable:
                first = None
            cached = (now, first)
            with self._schema_lock:
                self._since = cached
        return cached[1]

    def _volume_rollup_window(self, q: LogQuery, step: int) -> tuple[datetime, datetime] | None:
        """The whole minutes [m0, m1) the rollup can answer for this query, or None.

        Only without text or host filters, with a whole-minute step, with the setting on and
        the table present, and only from the rollup's first minute (it never back-fills).
        """
        if not self.stored_columns or q.text is not None or q.host is not None or step % 60 != 0:
            return None
        if q.min_level is not None and LEVEL_CANONICAL.get(q.min_level.upper()) is None:
            return None
        if not self.schema_status()["rollup"]:
            return None
        since = self._rollup_since()
        if since is None:
            return None
        m0 = max(since, _ceil_minute(_utc(q.start)))
        m1 = _utc(q.end).replace(second=0, microsecond=0)
        if m1 <= m0:
            return None
        return m0, m1

    def volume(self, q: LogQuery, step_seconds: int) -> list[tuple[datetime, int]]:
        """Number of matching lines per time bucket, oldest first.

        With the 1-minute rollup in place, whole minutes come from it and only the edges
        (before its first minute, and the partial first and last minute) are counted in
        otel_logs, so the result is the same as counting otel_logs alone.
        """
        step = max(1, int(step_seconds))
        where, params = build_where(q, stored=self.uses_stored_columns())
        params["step"] = step
        bucket = "toStartOfInterval(Timestamp, toIntervalSecond({step:UInt32}))"
        window = self._volume_rollup_window(q, step)
        if window is None:
            sql = (
                f"SELECT {bucket} AS bucket, count() "
                f"FROM {self.database}.otel_logs WHERE {where} GROUP BY bucket ORDER BY bucket"
            )
            return [(_utc(row[0]), int(row[1])) for row in self._query(sql, params).result_rows]

        m0, m1 = window
        params["m0"], params["m1"] = m0, m1  # aware UTC: the driver converts to the server time zone
        rollup_where = ["minute >= {m0:DateTime}", "minute < {m1:DateTime}"]
        if q.components is not None:
            rollup_where.append("component IN {scope_components:Array(String)}")
        if q.app is not None:
            rollup_where.append("app = {app:String}")
        if q.component is not None:
            rollup_where.append("component = {component:String}")
        if "min_sev" in params:
            rollup_where.append("sev >= {min_sev:UInt8}")
        edge_sql = (
            f"SELECT {bucket} AS bucket, count() FROM {self.database}.otel_logs "
            f"WHERE {where} AND (Timestamp < {{m0:DateTime}} OR Timestamp >= {{m1:DateTime}}) GROUP BY bucket"
        )
        rollup_sql = (
            f"SELECT toStartOfInterval(minute, toIntervalSecond({{step:UInt32}})) AS bucket, sum(lines) "
            f"FROM {self.database}.{VOLUME_TABLE} WHERE {' AND '.join(rollup_where)} GROUP BY bucket"
        )
        got = gather(
            {
                "edge": lambda: self._query(edge_sql, dict(params)).result_rows,
                "rollup": lambda: self._query(rollup_sql, dict(params)).result_rows,
            }
        )
        totals: dict[datetime, int] = {}
        for part in (got["edge"], got["rollup"]):
            if isinstance(part, StoreUnavailable):
                raise part
            for row in part:
                key = _utc(row[0])
                totals[key] = totals.get(key, 0) + int(row[1])
        return sorted((k, v) for k, v in totals.items() if v > 0)

    def facets(self, q: LogQuery, top: int = 10) -> dict[str, list[tuple[str, int]]]:
        """Most common app, component, host and level among the matching lines."""
        stored = self.uses_stored_columns()
        col = STORED_COLUMNS if stored else MAP_COLUMNS
        where, params = build_where(q, stored=stored)
        params["top"] = top

        def one(expr: str) -> Callable[[], list[tuple[str, int]]]:
            sql = (
                f"SELECT {expr} AS v, count() AS n FROM {self.database}.otel_logs "
                f"WHERE {where} AND {expr} != '' GROUP BY v ORDER BY n DESC LIMIT {{top:UInt32}}"
            )
            return lambda: [(str(r[0]), int(r[1])) for r in self._query(sql, dict(params)).result_rows]

        # The 4 facet queries run at the same time; one slow or failed facet is left out
        # (the API then says "degraded") instead of blanking the others.
        results = gather(
            {
                "app": one(col["app"]),
                "component": one(col["component"]),
                "host": one(col["host"]),
                "level": one("upper(SeverityText)"),
            },
            timeout_s=FACET_TIMEOUT_S,
        )
        out = {k: v for k, v in results.items() if not isinstance(v, StoreUnavailable)}
        if not out:
            first = next(iter(results.values()))
            raise first if isinstance(first, StoreUnavailable) else StoreUnavailable("facets failed")
        return out

    def pattern_counts(
        self, q: LogQuery, patterns: dict[str, str], since_short: datetime
    ) -> dict[str, PatternCount]:
        """count_15m, count_24h, first_seen and last_seen for each regex, in one query."""
        if not patterns:
            return {}
        where, params = build_where(q, stored=self.uses_stored_columns())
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
        stored = self.uses_stored_columns()
        dim_map = STORED_COLUMNS if stored else MAP_COLUMNS
        dims = [dim_map[k] for k in by if k in dim_map]
        step = max(60, int(step_seconds))
        where, params = build_where(q, stored=stored)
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
        sql, params = build_search_sql(q, database=self.database, stored=self.uses_stored_columns())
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
