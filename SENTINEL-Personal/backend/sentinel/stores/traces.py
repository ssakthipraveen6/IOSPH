"""Application traces (phase 2): services, the service map, trace lists and single traces.

Two sources, because the gateway samples traces but not the metrics made from them:

- service and operation numbers and the service map come from VictoriaMetrics, from the
  gateway's ``spanmetrics`` (traces_span_metrics_*) and ``servicegraph``
  (traces_service_graph_*) connectors, which count every request;
- trace lists and single traces come from ClickHouse ``otel_traces`` (the sampled traces:
  every error, every slow request and sample_pct percent of the rest).

Service names map back to apps through each app's ``tracing`` block (service_name, services).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from sentinel.stores.logs import ClickHouseLogStore
from sentinel.stores.metrics import StoreUnavailable

CALLS = "traces_span_metrics_calls_total"
DURATION = "traces_span_metrics_duration_milliseconds_bucket"
EDGES = "traces_service_graph_request_total"
EDGES_FAILED = "traces_service_graph_request_failed_total"
SERVER_KINDS = '"SPAN_KIND_SERVER|SPAN_KIND_CONSUMER"'
ERROR = "STATUS_CODE_ERROR"
_SAFE = re.compile(r"^[A-Za-z0-9_.:\-/ ]{1,200}$")


@dataclass
class ServiceStat:
    name: str
    app: str | None
    calls: float
    errors: float
    error_pct: float
    p95_ms: float | None
    rate_per_min: float


@dataclass
class OperationStat:
    name: str
    calls: float
    errors: float
    p95_ms: float | None


@dataclass
class Edge:
    client: str
    server: str
    calls: float
    errors: float


@dataclass
class TraceQuery:
    start: datetime
    end: datetime
    service: str | None = None
    operation: str | None = None
    errors_only: bool = False
    min_ms: float | None = None
    limit: int = 100


@dataclass
class TraceSummary:
    trace_id: str
    service: str
    operation: str
    started_at: datetime
    duration_ms: float
    error: bool
    app: str | None = None


@dataclass
class Span:
    span_id: str
    parent_id: str
    service: str
    name: str
    kind: str
    started_at: datetime
    duration_ms: float
    error: bool
    status_message: str = ""
    attributes: dict[str, str] = field(default_factory=dict)


class TraceStore(Protocol):
    def services(self, window_min: int) -> list[ServiceStat]: ...
    def operations(self, service: str, window_min: int) -> list[OperationStat]: ...
    def edges(self, window_min: int) -> list[Edge]: ...
    def traces(self, q: TraceQuery) -> list[TraceSummary]: ...
    def trace(self, trace_id: str) -> list[Span]: ...


def safe_label(value: str) -> str:
    """A service or operation name used inside PromQL: refuse anything that could break out."""
    if not _SAFE.match(value):
        raise ValueError("unsupported characters in name")
    return value.replace("\\", "\\\\").replace('"', '\\"')


def to_dict(obj: Any) -> dict:
    out = asdict(obj)
    for k, v in out.items():
        if isinstance(v, datetime):
            out[k] = v.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return out


class RealTraceStore:
    """VictoriaMetrics for numbers and the service map, ClickHouse for the traces themselves."""

    def __init__(self, metrics: Any, clickhouse: ClickHouseLogStore | None, app_of_service: Any) -> None:
        self._m = metrics
        self._ch = clickhouse
        self._app_of = app_of_service  # callable: service name -> app id or None

    # -- VictoriaMetrics ----------------------------------------------------------------------
    def _by(self, query: str, key: str) -> dict[str, float]:
        return {s.labels.get(key, ""): float(s.value) for s in self._m.instant(query)}

    def services(self, window_min: int) -> list[ServiceStat]:
        w = f"{window_min}m"
        sel = f'span_kind=~{SERVER_KINDS}'
        calls = self._by(f"sum by (service_name) (increase({CALLS}{{{sel}}}[{w}]))", "service_name")
        errors = self._by(f'sum by (service_name) (increase({CALLS}{{{sel},status_code="{ERROR}"}}[{w}]))', "service_name")
        p95 = self._by(
            f"histogram_quantile(0.95, sum by (service_name, le) (increase({DURATION}{{{sel}}}[{w}])))", "service_name"
        )
        out = []
        for name, n in calls.items():
            if not name:
                continue
            e = errors.get(name, 0.0)
            out.append(ServiceStat(
                name=name, app=self._app_of(name), calls=round(n), errors=round(e),
                error_pct=round(100 * e / n, 2) if n else 0.0,
                p95_ms=_num(p95.get(name)),
                rate_per_min=round(n / window_min, 2),
            ))
        return sorted(out, key=lambda s: (-s.error_pct, -s.calls, s.name))

    def operations(self, service: str, window_min: int) -> list[OperationStat]:
        w = f"{window_min}m"
        sel = f'service_name="{safe_label(service)}",span_kind=~{SERVER_KINDS}'
        calls = self._by(f"sum by (span_name) (increase({CALLS}{{{sel}}}[{w}]))", "span_name")
        errors = self._by(f'sum by (span_name) (increase({CALLS}{{{sel},status_code="{ERROR}"}}[{w}]))', "span_name")
        p95 = self._by(f"histogram_quantile(0.95, sum by (span_name, le) (increase({DURATION}{{{sel}}}[{w}])))", "span_name")
        out = [
            OperationStat(name=k, calls=round(v), errors=round(errors.get(k, 0.0)),
                          p95_ms=_num(p95.get(k)))
            for k, v in calls.items() if k
        ]
        return sorted(out, key=lambda o: (-o.calls, o.name))

    def edges(self, window_min: int) -> list[Edge]:
        w = f"{window_min}m"
        calls = self._m.instant(f"sum by (client, server) (increase({EDGES}[{w}]))")
        failed = {
            (s.labels.get("client", ""), s.labels.get("server", "")): float(s.value)
            for s in self._m.instant(f"sum by (client, server) (increase({EDGES_FAILED}[{w}]))")
        }
        out = []
        for s in calls:
            c, sv = s.labels.get("client", ""), s.labels.get("server", "")
            if c and sv and s.value > 0:
                out.append(Edge(client=c, server=sv, calls=round(float(s.value)), errors=round(failed.get((c, sv), 0.0))))
        return sorted(out, key=lambda e: (e.client, e.server))

    # -- ClickHouse ---------------------------------------------------------------------------
    def _query(self, sql: str, params: dict[str, Any]) -> Any:
        if self._ch is None:
            raise StoreUnavailable("ClickHouse not configured")
        return self._ch._query(sql, params)

    def traces(self, q: TraceQuery) -> list[TraceSummary]:
        db = self._ch.database if self._ch else "sentinel"
        where = ["Timestamp >= {start:DateTime64(9)}", "Timestamp <= {end:DateTime64(9)}"]
        params: dict[str, Any] = {"start": q.start, "end": q.end, "limit": int(min(max(q.limit, 1), 500))}
        if q.service:
            # Entry spans of that service.
            where += ["ServiceName = {service:String}", "(ParentSpanId = '' OR SpanKind ILIKE '%server%' OR SpanKind ILIKE '%consumer%')"]
            params["service"] = q.service
        else:
            where.append("ParentSpanId = ''")
        if q.operation:
            where.append("SpanName = {operation:String}")
            params["operation"] = q.operation
        if q.errors_only:
            where.append("StatusCode ILIKE '%error%'")
        if q.min_ms is not None:
            where.append("Duration >= {min_ns:UInt64}")
            params["min_ns"] = int(q.min_ms * 1_000_000)
        sql = (
            "SELECT TraceId, ServiceName, SpanName, Timestamp, Duration / 1e6 AS ms, StatusCode, "
            "ResourceAttributes['sentinel.app'] AS app "
            f"FROM {db}.otel_traces WHERE {' AND '.join(where)} ORDER BY Timestamp DESC LIMIT {{limit:UInt32}}"
        )
        res = self._query(sql, params)
        return [
            TraceSummary(
                trace_id=r[0], service=r[1], operation=r[2], started_at=_utc(r[3]), duration_ms=round(float(r[4]), 2),
                error="error" in str(r[5]).lower(), app=(r[6] or self._app_of(r[1])),
            )
            for r in res.result_rows
        ]

    def trace(self, trace_id: str) -> list[Span]:
        if not re.fullmatch(r"[0-9a-fA-F]{16,32}", trace_id):
            raise ValueError("not a trace id")
        db = self._ch.database if self._ch else "sentinel"
        sql = (
            "SELECT SpanId, ParentSpanId, ServiceName, SpanName, SpanKind, Timestamp, Duration / 1e6, StatusCode, "
            "StatusMessage, SpanAttributes "
            f"FROM {db}.otel_traces WHERE TraceId = {{tid:String}} ORDER BY Timestamp LIMIT 2000"
        )
        res = self._query(sql, {"tid": trace_id.lower()})
        return [
            Span(
                span_id=r[0], parent_id=r[1], service=r[2], name=r[3], kind=str(r[4]), started_at=_utc(r[5]),
                duration_ms=round(float(r[6]), 2), error="error" in str(r[7]).lower(), status_message=r[8] or "",
                attributes={k: str(v) for k, v in dict(r[9] or {}).items() if not _secretish(k)},
            )
            for r in res.result_rows
        ]


def _num(v: float | None) -> float | None:
    """Rounded value, or None for no data / NaN / Inf (histogram_quantile with no requests)."""
    if v is None or v != v or v in (float("inf"), float("-inf")):
        return None
    return round(v, 1)


def _secretish(key: str) -> bool:
    k = key.lower()
    return any(x in k for x in ("authorization", "password", "token", "cookie", "secret"))


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def service_app_map(inventory: Any) -> dict[str, str]:
    """Service name → app id, from each app's tracing block (also for apps with tracing off)."""
    out: dict[str, str] = {}
    for app_id, app in inventory.apps.items():
        tr = getattr(app, "tracing", None)
        if tr is None:
            continue
        for name in tr.names(app_id):
            out.setdefault(name, app_id)
    return out


def default_window(now: datetime | None = None, minutes: int = 60) -> tuple[datetime, datetime]:
    end = now or datetime.now(timezone.utc)
    return end - timedelta(minutes=minutes), end


def service_graph_links(metrics: Any, inventory: Any, now: datetime, window_min: int = 60) -> list:
    """``calls`` links between apps seen in the service graph (client app → server app).

    Calls inside one app, and calls to services no app claims (databases, LDAP and other
    virtual nodes), are left out: those already have their own links."""
    from sentinel.inventory.depmap import Link

    apps = service_app_map(inventory)
    store = RealTraceStore(metrics, None, apps.get)
    seen: dict[tuple[str, str], int] = {}
    for e in store.edges(window_min):
        a, b = apps.get(e.client), apps.get(e.server)
        if a and b and a != b:
            seen[(a, b)] = seen.get((a, b), 0) + int(e.calls)
    return [
        Link(f"app:{a}", f"app:{b}", "calls", "traces", 0.9, now)
        for (a, b), _n in sorted(seen.items())
    ]
