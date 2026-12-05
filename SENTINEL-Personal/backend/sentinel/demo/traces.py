"""stg_demo traces: a believable service map, operations and traces for the demo apps with tracing on.

Numbers are deterministic for a given minute so pages do not flicker, and change over the day.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sentinel.envscope import current_env
from sentinel.inventory.loader import InventoryStore
from sentinel.stores.traces import Edge, OperationStat, ServiceStat, Span, TraceQuery, TraceStore, TraceSummary, service_app_map

# (client, server, calls per minute, error share). "postgresql" and "ldap" are servicegraph virtual nodes.
_EDGES = [
    ("demo-jenkins-controller", "demo-artifactory", 420, 0.004),
    ("demo-jenkins-controller", "demo-bitbucket", 180, 0.002),
    ("demo-bitbucket", "demo-artifactory", 35, 0.0),
    ("demo-artifactory", "postgresql", 900, 0.001),
    ("demo-bitbucket", "postgresql", 300, 0.0),
    ("demo-jenkins-controller", "ldap", 25, 0.03),
]
# service -> [(operation, share of calls, typical ms, error share)]
_OPS = {
    "demo-jenkins-controller": [("GET /job/{name}/", 0.4, 140, 0.002), ("POST /job/{name}/build", 0.15, 380, 0.01),
                                ("GET /queue/api/json", 0.35, 45, 0.0), ("POST /j_spring_security_check", 0.1, 620, 0.04)],
    "demo-artifactory": [("GET /artifactory/api/npm/{repo}", 0.45, 85, 0.002), ("PUT /artifactory/{repo}/{path}", 0.2, 520, 0.006),
                         ("GET /artifactory/api/storage/{repo}", 0.35, 60, 0.0)],
    "demo-bitbucket": [("GET /rest/api/1.0/projects/{key}/repos", 0.5, 120, 0.001), ("POST /scm/{project}/{repo}.git/git-upload-pack", 0.5, 900, 0.004)],
}


class DemoTraceStore:
    def __init__(self, demo_inventory_dir: Path) -> None:
        self._dir = demo_inventory_dir
        self._apps: dict[str, str] | None = None

    def _app_of(self, service: str) -> str | None:
        if self._apps is None:
            store = InventoryStore(self._dir, default_env="stg_demo")
            store.reload()
            self._apps = service_app_map(store.everything)
        return self._apps.get(service)

    @staticmethod
    def _rng(*key: object) -> random.Random:
        minute = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        return random.Random(hash((minute.isoformat(), *key)) & 0xFFFFFFFF)

    def services(self, window_min: int) -> list[ServiceStat]:
        out = []
        for svc, ops in _OPS.items():
            inbound = sum(c for _cl, s, c, _e in _EDGES if s == svc) or 300
            r = self._rng("svc", svc)
            calls = inbound * window_min * r.uniform(0.9, 1.1)
            errors = calls * sum(share * err for _n, share, _ms, err in ops)
            p95 = max(ms for _n, _s, ms, _e in ops) * r.uniform(1.1, 1.6)
            out.append(ServiceStat(svc, self._app_of(svc), round(calls), round(errors), round(100 * errors / calls, 2),
                                   round(p95, 1), round(calls / window_min, 2)))
        return sorted(out, key=lambda s: (-s.error_pct, -s.calls, s.name))

    def operations(self, service: str, window_min: int) -> list[OperationStat]:
        total = next((s.calls for s in self.services(window_min) if s.name == service), 0)
        r = self._rng("ops", service)
        return [
            OperationStat(name, round(total * share), round(total * share * err), round(ms * r.uniform(1.2, 1.8), 1))
            for name, share, ms, err in _OPS.get(service, [])
        ]

    def edges(self, window_min: int) -> list[Edge]:
        return [Edge(c, s, round(n * window_min), round(n * window_min * e)) for c, s, n, e in _EDGES]

    def traces(self, q: TraceQuery) -> list[TraceSummary]:
        out = []
        services = [q.service] if q.service else list(_OPS)
        span = max(60.0, (q.end - q.start).total_seconds())
        for svc in services:
            r = random.Random(f"tr|{svc}|{q.end:%Y%m%d%H}")
            for i in range(40):
                name, _share, ms, err = r.choice(_OPS.get(svc, [("GET /", 1, 100, 0.0)]))
                error = r.random() < max(err * 20, 0.02)
                dur = ms * (r.lognormvariate(0, 0.6) + (3 if error else 0))
                at = q.end - timedelta(seconds=r.uniform(0, span))
                # The first byte names the service, so the trace page shows the same service.
                tid = f"{list(_OPS).index(svc) if svc in _OPS else 0:02x}{r.getrandbits(120):030x}"
                if q.operation and name != q.operation:
                    continue
                if q.errors_only and not error:
                    continue
                if q.min_ms is not None and dur < q.min_ms:
                    continue
                out.append(TraceSummary(tid, svc, name, at, round(dur, 2), error, self._app_of(svc)))
        out.sort(key=lambda t: t.started_at, reverse=True)
        return out[: q.limit]

    def trace(self, trace_id: str) -> list[Span]:
        r = random.Random(trace_id)
        names = list(_OPS)
        svc = names[int(trace_id[:2], 16) % len(names)] if len(trace_id) >= 2 else names[0]
        name, _s, ms, _e = r.choice(_OPS[svc])
        start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=r.randint(1, 50))
        total = ms * r.uniform(1.0, 2.5)
        spans = [Span(f"{r.getrandbits(64):016x}", "", svc, name, "Server", start, round(total, 2), False,
                      attributes={"http.request.method": name.split()[0], "http.route": name.split()[1]})]
        t = start + timedelta(milliseconds=total * 0.05)
        for c, server, _n, _e in [e for e in _EDGES if e[0] == svc]:
            d = total * r.uniform(0.1, 0.35)
            child = Span(f"{r.getrandbits(64):016x}", spans[0].span_id, svc, f"call {server}", "Client", t, round(d, 2),
                         error=server == "ldap" and r.random() < 0.3, attributes={"server.address": server})
            spans.append(child)
            if server in _OPS:
                op = r.choice(_OPS[server])[0]
                spans.append(Span(f"{r.getrandbits(64):016x}", child.span_id, server, op, "Server",
                                  t + timedelta(milliseconds=1), round(d * 0.9, 2), False))
            t += timedelta(milliseconds=d)
        if any(s.error for s in spans):
            spans[0].error = True
            spans[0].status_message = "downstream call failed"
        return spans


class EnvRoutedTraceStore:
    """DemoTraceStore in stg_demo, the real store elsewhere."""

    def __init__(self, real: TraceStore, demo: TraceStore) -> None:
        self._real = real
        self._demo = demo

    def _t(self) -> TraceStore:
        return self._demo if current_env.get() == "stg_demo" else self._real

    def services(self, window_min: int) -> list[ServiceStat]:
        return self._t().services(window_min)

    def operations(self, service: str, window_min: int) -> list[OperationStat]:
        return self._t().operations(service, window_min)

    def edges(self, window_min: int) -> list[Edge]:
        return self._t().edges(window_min)

    def traces(self, q: TraceQuery) -> list[TraceSummary]:
        return self._t().traces(q)

    def trace(self, trace_id: str) -> list[Span]:
        return self._t().trace(trace_id)
