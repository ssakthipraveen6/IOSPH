"""Plan 14 part D: code-level tracing (off by default)."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import yaml

from sentinel.collect.agent_config import host_runs_tracing, render_agent_config
from sentinel.collect.gateway_config import render_gateway_config, tracing_apps
from sentinel.collect.tracing_agent import render_tracing_env, tracing_hosts
from sentinel.config import Settings
from sentinel.inventory.depmap import build_dependency_map
from sentinel.inventory.drift import compute_drift
from sentinel.inventory.models import TracingConfig
from sentinel.stores.metrics import Sample
from sentinel.stores.traces import RealTraceStore, TraceQuery, safe_label, service_app_map, service_graph_links
from tests.discovery.test_discovery import _inv

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def _traced_inv():
    inv = _inv()
    inv.apps["jenkins"].tracing = TracingConfig(enabled=True, service_name="jenkins-ctl", components=["ctl"], sample_pct=5)
    inv.apps["artifactory"].tracing = TracingConfig(enabled=True, sample_pct=20, slow_ms=800)
    return inv


class _Sw:
    def __init__(self, off=()):
        self.off = set(off)

    def is_on(self, kind, key):
        return (kind, key) not in self.off


def _settings():
    return Settings(environment="staging", victoria_nodes=["http://vm1:8428"], clickhouse_nodes=["http://ch1:8123", "http://ch2:8123"],
                    _env_file=None)


def test_gateway_has_no_traces_pipeline_until_an_app_turns_tracing_on():
    doc = yaml.safe_load(render_gateway_config(_inv(), _settings()))
    assert not any(p.startswith("traces") for p in doc["service"]["pipelines"])
    assert "tail_sampling" not in doc["processors"]


def test_gateway_traces_pipeline_sampling_and_span_metrics():
    doc = yaml.safe_load(render_gateway_config(_traced_inv(), _settings()))
    pipes = doc["service"]["pipelines"]
    # resource/identity adds the receiving gateway (collector_id, site) to every trace (final plan C1).
    assert pipes["traces"]["processors"] == ["memory_limiter", "tail_sampling", "resource/identity", "batch"]
    assert pipes["traces/metrics"]["exporters"] == ["spanmetrics", "servicegraph"]
    assert pipes["metrics/traces"]["receivers"] == ["spanmetrics", "servicegraph"]
    assert {"traces/ch1", "traces/ch2"} <= set(pipes)
    assert doc["exporters"]["clickhouse/ch1"]["traces_table_name"] == "otel_traces"
    pol = {p["name"]: p for p in doc["processors"]["tail_sampling"]["policies"]}
    assert pol["slow"]["latency"]["threshold_ms"] == 800
    sub = pol["sample-jenkins"]["and"]["and_sub_policy"]
    assert sub[0]["string_attribute"]["values"] == ["jenkins-ctl"] and sub[1]["probabilistic"]["sampling_percentage"] == 5
    assert doc["connectors"]["spanmetrics"]["namespace"] == "traces.span.metrics"
    # Every pipeline's components exist.
    for name, p in pipes.items():
        for r in p["receivers"]:
            assert r in doc["receivers"] or r in doc["connectors"], (name, r)
        for e in p["exporters"]:
            assert e in doc["exporters"] or e in doc["connectors"], (name, e)
        for pr in p.get("processors", []):
            assert pr in doc["processors"], (name, pr)


def test_switch_off_removes_tracing():
    assert tracing_apps(_traced_inv(), _Sw(off={("collector", "traces")})) == []
    assert [a["app"] for a in tracing_apps(_traced_inv(), _Sw(off={("app", "jenkins")}))] == ["artifactory"]


def test_agent_forwards_traces_only_on_traced_hosts():
    inv = _traced_inv()
    s = _settings()
    doc = yaml.safe_load(render_agent_config("jnk-01", inv, s, os_family="linux"))
    assert doc["service"]["pipelines"]["traces"]["exporters"] == ["otlphttp/vip"]
    assert "traces" not in yaml.safe_load(render_agent_config("jnk-01", _inv(), s, os_family="linux"))["service"]["pipelines"]
    win = yaml.safe_load(render_agent_config("art-01", inv, s, os_family="windows"))
    assert "traces" in win["service"]["pipelines"]
    app = inv.apps["jenkins"]
    assert host_runs_tracing(app, app.components[0]) and not host_runs_tracing(app, app.components[1])


def test_java_agent_settings():
    inv = _traced_inv()
    assert tracing_hosts("jenkins", inv) == [("jnk-01", "ctl"), ("jnk-02", "ctl")]
    env = render_tracing_env("jenkins", "ctl", "jnk-01", inv, "prod", "windows")
    assert r"JAVA_TOOL_OPTIONS=-javaagent:C:\sentinel\agent\opentelemetry-javaagent.jar" in env
    assert "OTEL_SERVICE_NAME=jenkins-ctl" in env and "OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318" in env
    assert "sentinel.component=jenkins/ctl" in env and "Bearer" not in env


class _Metrics:
    def __init__(self, by_metric):
        self.by_metric = by_metric
        self.queries = []

    def instant(self, q, extra_filters=None):
        self.queries.append(q)
        for key, rows in self.by_metric.items():
            if key in q:
                return [Sample(labels=l, value=v, at=NOW, name="x") for l, v in rows]
        return []


def test_service_stats_and_graph_links():
    m = _Metrics({
        "histogram_quantile": [({"service_name": "jenkins-ctl"}, 420.0), ({"service_name": "artifactory"}, float("nan"))],
        'status_code="STATUS_CODE_ERROR"': [({"service_name": "jenkins-ctl"}, 6.0)],
        "traces_span_metrics_calls_total": [({"service_name": "jenkins-ctl"}, 600.0), ({"service_name": "artifactory"}, 1200.0)],
        "request_failed_total": [({"client": "jenkins-ctl", "server": "artifactory"}, 3.0)],
        "traces_service_graph_request_total": [({"client": "jenkins-ctl", "server": "artifactory"}, 300.0),
                                               ({"client": "artifactory", "server": "postgresql"}, 900.0)],
    })
    inv = _traced_inv()
    store = RealTraceStore(m, None, service_app_map(inv).get)
    svcs = {s.name: s for s in store.services(60)}
    assert svcs["jenkins-ctl"].app == "jenkins" and svcs["jenkins-ctl"].error_pct == 1.0 and svcs["jenkins-ctl"].p95_ms == 420.0
    assert svcs["artifactory"].p95_ms is None and svcs["artifactory"].rate_per_min == 20.0
    edges = store.edges(60)
    assert [(e.client, e.server, e.errors) for e in edges][0] == ("artifactory", "postgresql", 0)
    links = service_graph_links(m, inv, NOW)
    assert [(ln.src, ln.dst, ln.kind, ln.source) for ln in links] == [("app:jenkins", "app:artifactory", "calls", "traces")]

    # Undeclared app-to-app calls show as drift.
    dm = build_dependency_map(inv, links, now=NOW)
    findings = compute_drift(inv, dm)
    assert any(f.kind == "undeclared_dependency" and "jenkins -> artifactory" in str(f) for f in findings)


def test_names_are_checked_before_promql_and_trace_ids_before_sql():
    import pytest

    assert safe_label("jenkins-ctl") == "jenkins-ctl"
    with pytest.raises(ValueError):
        safe_label('x"}) or vector(1')
    store = RealTraceStore(_Metrics({}), None, lambda _n: None)
    with pytest.raises(ValueError):
        store.trace("'; DROP TABLE x")


def test_trace_list_sql_is_parameterised():
    seen = {}

    class _Ch:
        database = "sentinel"

        def _query(self, sql, params):
            seen["sql"], seen["params"] = sql, params
            return SimpleNamespace(result_rows=[("ab" * 16, "jenkins-ctl", "GET /", NOW, 12.5, "STATUS_CODE_ERROR", "")])

    store = RealTraceStore(_Metrics({}), _Ch(), {"jenkins-ctl": "jenkins"}.get)
    out = store.traces(TraceQuery(start=NOW - timedelta(hours=1), end=NOW, service="jenkins-ctl", errors_only=True, min_ms=100))
    assert out[0].error and out[0].app == "jenkins"
    assert "{service:String}" in seen["sql"] and seen["params"]["min_ns"] == 100_000_000 and "jenkins-ctl" not in seen["sql"]
