"""Regression tests for the 6 Dec 2026 end-to-end findings (docs/validation/e2e-validation-2026-12-06.md)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from sentinel.config import Settings
from sentinel.envscope import Scope
from sentinel.inventory.loader import InventoryStore
from sentinel.stores.metrics import Sample, Series
from tests.conftest import copy_example_hosts
from tests.jobs.test_registry import _make_ctx

ROOT = Path(__file__).parents[3]
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _example_store(tmp_path: Path) -> InventoryStore:
    example = ROOT / "fixtures/inventory-example"
    (tmp_path / "shared.yaml").write_text((example / "shared.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    apps = tmp_path / "apps"
    apps.mkdir()
    for name in ("jenkins.yaml", "bitbucket.yaml"):
        if (example / "apps" / name).exists():
            (apps / name).write_text((example / "apps" / name).read_text(encoding="utf-8"), encoding="utf-8")
    copy_example_hosts(apps)
    store = InventoryStore(tmp_path)
    assert store.reload().errors == []
    return store


# --- 1: migration id longer than alembic's VARCHAR(32) --------------------------------------

def test_migration_env_widens_alembic_version_on_postgres():
    text = (ROOT / "backend/migrations/env.py").read_text(encoding="utf-8")
    assert "VARCHAR(64)" in text and "_widen_version_column(connection)" in text


def test_models_import_every_table_migrations_create():
    import sentinel.models  # noqa: F401
    from sentinel.db import Base

    assert {"db_query_stats", "saved_searches"} <= set(Base.metadata.tables)


# --- 2: node-group ids are in the PROD/STG scope -----------------------------------------------

def test_scope_lists_node_group_ids_as_components(tmp_path):
    store = _example_store(tmp_path)
    inv = store.everything
    groups = [f"{a}/{g.id}" for a, app in inv.apps.items() for g in app.node_groups]
    assert groups, "example inventory has node groups"
    sc = Scope.of(inv)
    assert all(sc.has_component(g) for g in groups)


# --- 3: ClickHouse returns naive datetimes ---------------------------------------------------

def test_log_store_rows_are_timezone_aware():
    from sentinel.stores.logs import ClickHouseLogStore, LogQuery

    class Res:
        def __init__(self, rows):
            self.result_rows = rows

    store = ClickHouseLogStore.__new__(ClickHouseLogStore)
    store.database = "otel"
    naive = datetime(2026, 12, 6, 11, 0)
    store._query = lambda sql, params: Res([(naive, "bitbucket/cluster-emea", 10, 2)])
    rows = store.counts(LogQuery(start=NOW - timedelta(hours=1), end=NOW, app="bitbucket"), by=["component"])
    assert rows[0].bucket.tzinfo is not None
    assert rows[0].bucket < NOW  # comparing with an aware time no longer raises
    store._query = lambda sql, params: Res([(naive, 5)])
    assert store.volume(LogQuery(start=NOW - timedelta(hours=1), end=NOW), 60)[0][0].tzinfo is not None


# --- 4: probe events pass the agent's level filter ------------------------------------------

def test_probe_logs_carry_severity_and_agent_filter_lets_probe_scope_through():
    import sys

    sys.path.insert(0, str(ROOT / "probe"))
    from sentinel_probe.otlp import build_logs_payload

    rec = build_logs_payload([{"event": "file_changed", "path": "/etc/x"}], "h1", "jenkins")
    log = rec["resourceLogs"][0]["scopeLogs"][0]
    assert log["scope"]["name"] == "sentinel-probe"
    assert log["logRecords"][0]["severityNumber"] == 9
    for tpl in ("agent-linux.yaml.j2", "agent-windows.yaml.j2"):
        text = (ROOT / "backend/sentinel/collect/templates" / tpl).read_text(encoding="utf-8")
        assert 'instrumentation_scope.name != "sentinel-probe" and (severity_number == 0' in text


# --- 6: internal service latency metric --------------------------------------------------------

def test_internal_service_latency_reads_url_response_ms():
    src = (ROOT / "backend/sentinel/packs/internal_service/poller.py").read_text(encoding="utf-8")
    assert "url_duration_ms" not in src and "url_response_ms" in src


# --- 5: golden signals without a producer -------------------------------------------------------

def test_signal_coverage_flags_metrics_no_collector_writes(tmp_path):
    from sentinel import signal_coverage as sc

    assert sc.metrics_in('avg(rate(foo_total{a="b"}[5m])) / max by (x) (bar_ms)') == ["foo_total", "bar_ms"]
    assert sc.is_produced("pack_up") and sc.is_produced("system_cpu_time_seconds_total")
    # Plan 18 Step 4 implemented real mirror sync lag collection in packs/bitbucket/poller.py
    assert sc.is_produced("bitbucket_mirror_sync_lag_seconds")
    assert not sc.is_produced("no_such_collector_metric_xyz")
    store = _example_store(tmp_path)
    rows = sc.coverage(store.everything, {"pack_up"})
    states = {r["state"] for r in rows}
    assert "needs_exporter" in states
    assert all(r["fix"] for r in rows if r["state"] != "ok")


# --- M1, M2: host CPU and host up from OTLP host metrics ---------------------------------------

def test_host_queries_do_not_depend_on_up_or_per_core_labels():
    from sentinel.health.host_pct import HOST_CPU_BUSY_QUERY, HOST_UP_QUERY

    assert "present_over_time" in HOST_UP_QUERY
    # idle seconds divided by all CPU seconds: right without a per-core label
    assert "/ sum by (host_name, host) (rate(" in HOST_CPU_BUSY_QUERY
    assert "system_cpu_utilization" in HOST_CPU_BUSY_QUERY


def test_hosts_api_uses_the_new_queries():
    from sentinel.api import hosts

    assert hosts.HOST_UP_QUERY.startswith("max by (host_name, host) (up) or")


# --- M4: *_used_pct derived from host metrics ---------------------------------------------------

def test_derive_host_pct_writes_percent_series_with_host_and_mount():
    from sentinel.health.host_pct import derive_host_pct

    class M:
        def instant(self, q):
            base = {"host_name": "lnx01", "sentinel_app": "jenkins", "sentinel_component": "jenkins/controller"}
            if "filesystem" in q:
                return [Sample({**base, "mountpoint": "/data"}, 91.234, NOW)]
            if "memory" in q:
                return [Sample(base, 55.0, NOW)]
            return [Sample(base, 12.5, NOW), Sample({"host_name": "x"}, float("nan"), NOW)]

    out: list[Sample] = []

    class W:
        def write(self, samples):
            out.extend(samples)

    n = derive_host_pct(M(), W(), NOW)
    names = {s.name for s in out}
    assert names == {"cpu_used_pct", "cpu_10m_pct", "mem_used_pct", "disk_used_pct"}
    disk = next(s for s in out if s.name == "disk_used_pct")
    assert disk.labels["host"] == "lnx01" and disk.labels["mount"] == "/data" and disk.value == 91.23
    assert n == len(out) and all(s.value == s.value for s in out)  # NaN dropped


def test_capacity_falls_back_to_host_metrics_until_used_pct_has_history():
    from sentinel.api.capacity import capacity_items

    start = NOW - timedelta(days=7)

    class M:
        def range(self, q, s, e, step, extra_filters=None):
            if q == "disk_used_pct" or q == "mem_used_pct" or q == "cpu_used_pct" or "filesystem" not in q:
                return []
            pts = [(start + timedelta(days=d), 60.0 + d * 4.5) for d in range(8)]
            return [Series({"host_name": "lnx01", "mountpoint": "/data"}, pts)]

    items = capacity_items(M(), Scope(), 5.0, 30)
    assert items and items[0]["metric"] == "disk_used_pct" and items[0]["host"] == "lnx01"
    assert items[0]["mount"] == "/data" and items[0]["hits_limit_at"]


# --- M3: fleet reads the 0.160 uptime metric and node-group hosts -------------------------------

def test_fleet_uses_uptime_seconds_total_and_lists_node_group_hosts(tmp_path):
    from sentinel.fleet import compute_fleet_states as compute_fleet

    store = _example_store(tmp_path)
    inv = store.everything
    grp_host = next(h for app in inv.apps.values() for g in app.node_groups if g.enabled for h in g.hosts)
    seen: list[str] = []

    class M:
        def instant(self, q):
            seen.append(q)
            if "uptime" in q:
                return [Sample({"host_name": grp_host, "service_version": "0.160.0"}, 100.0, NOW)]
            if "timestamp" in q:
                return [Sample({"host_name": grp_host}, NOW.timestamp(), NOW)]
            return []

    rows = compute_fleet(inv, M(), NOW)
    assert any("otelcol_process_uptime_seconds_total" in q for q in seen)
    row = next(r for r in rows if r.host == grp_host)
    assert row.state != "unknown_host" and row.agent_version == "0.160.0"


# --- M5: apps not set up yet raise no outage alerts ---------------------------------------------

def test_placeholder_app_is_not_polled_and_gets_no_down_rules(tmp_path):
    from sentinel.jobs.registry import _check_urls, _poll_packs, builtin_alert_rules
    from sentinel.switches import Switches

    ctx, written = _make_ctx(tmp_path, alert_on_placeholder_endpoints=False)
    calls: list[str] = []

    def answer(req):
        calls.append(str(req.url))
        return httpx.Response(500)

    ctx.http_factory = lambda: httpx.Client(transport=httpx.MockTransport(answer))
    _poll_packs(ctx)
    _check_urls(ctx)
    assert calls == []  # nothing sent to *.example.internal
    assert not [s for s in written if s.name in ("pack_up", "url_up")]
    reasons = {(s.name, s.labels.get("reason")) for s in written}
    assert ("pack_up_reason", "not_configured") in reasons and ("url_up_reason", "not_configured") in reasons
    inv = ctx.inventory_store.current
    rules = builtin_alert_rules(inv, Switches({}, {}, inv, NOW), ctx.settings)
    assert "jenkins_api_down" not in rules
    on = Settings(inventory_dir=tmp_path, alert_on_placeholder_endpoints=True)
    assert "jenkins_api_down" in builtin_alert_rules(inv, Switches({}, {}, inv, NOW), on)


def test_missing_token_secret_is_not_an_outage(tmp_path, monkeypatch):
    import sentinel.jobs.registry as reg

    ctx, written = _make_ctx(tmp_path)

    def no_secret(name):
        raise KeyError(f"missing env secret {name}")

    monkeypatch.setattr(reg, "get_secret", no_secret)
    ctx.http_factory = lambda: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    reg._poll_packs(ctx)
    assert not [s for s in written if s.name == "pack_up" and s.value == 0.0]
    assert any(s.name == "pack_up_reason" and s.labels.get("reason") == "secret_missing" for s in written)


# --- M6: one pack_up series per app, up or down -------------------------------------------------

def test_failed_poll_writes_pack_up_without_state_label(tmp_path, monkeypatch):
    import sentinel.jobs.registry as reg

    ctx, written = _make_ctx(tmp_path)
    monkeypatch.setattr(reg, "get_secret", lambda _n: "user:token")
    ctx.http_factory = lambda: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    reg._poll_packs(ctx)
    ups = [s for s in written if s.name == "pack_up"]
    assert ups and all("state" not in s.labels for s in ups)
    assert all(s.value == 0.0 for s in ups)


# --- Artifactory licence date "Jun 18, 2027" ------------------------------------------------------

def test_artifactory_licence_accepts_written_out_date(tmp_path):
    from sentinel.packs.artifactory.poller import ArtifactoryPack
    from sentinel.timeutil import parse_date_lenient

    assert parse_date_lenient("Jun 18, 2027") == datetime(2027, 6, 18, tzinfo=timezone.utc)
    assert parse_date_lenient("not a date") is None

    class App:
        app = "artifactory"
        components = []

    import sentinel.packs.artifactory.poller as mod

    orig = mod.resolve_url_and_auth
    mod.resolve_url_and_auth = lambda app, gs: ("https://af", {}, None)
    try:
        http = httpx.Client(transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"type": "Enterprise", "validThrough": "Jun 18, 2027"})))
        info = ArtifactoryPack().licence(App(), http, lambda n: "")
    finally:
        mod.resolve_url_and_auth = orig
    assert info.expires_at == datetime(2027, 6, 18, tzinfo=timezone.utc) and info.days_left > 0


def test_sonarqube_licence_bare_date_is_timezone_aware(monkeypatch):
    import sentinel.packs.sonarqube.poller as mod

    monkeypatch.setattr(mod, "resolve_url_and_auth", lambda app, gs: ("https://sq", {}, None))
    http = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"expiresAt": "2027-03-06", "loc": 1, "maxLoc": 2})))
    info = mod.SonarQubePack().licence(object(), http, lambda n: "")
    assert info.expires_at == datetime(2027, 3, 6, tzinfo=timezone.utc) and info.days_left > 0


def test_artifactory_storage_used_space_with_size_and_percent():
    from sentinel.packs.artifactory.poller import _used_pct

    assert _used_pct({"fileStoreSummary": {"usedSpace": "46 TB (92.0%)"}}) == 92.0
    assert _used_pct({"fileStoreSummary": {"usedSpace": "12.5%"}}) == 12.5
    assert _used_pct({"storage_used_pct": 40}) == 40.0


def test_groups_with_example_hosts_write_no_expected_count(tmp_path):
    from sentinel.jobs.estate_jobs import _groups

    ctx, written = _make_ctx(tmp_path, alert_on_placeholder_endpoints=False)
    ctx.http_factory = lambda: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    _groups(ctx)
    from sentinel.setup_check import all_placeholders

    app = ctx.inventory_store.current.apps["jenkins"]
    example_groups = {g.id for g in app.node_groups if g.discovery == "hosts" and all_placeholders(g.hosts)}
    example_groups |= {g.id for g in app.node_groups if g.discovery == "pack"}  # jenkins URL is an example
    assert example_groups
    expected = {s.labels["group"] for s in written if s.name == "sentinel_group_expected"}
    assert not (expected & example_groups)
    not_conf = {s.labels["group"] for s in written if s.name == "sentinel_group_state" and s.labels.get("state") == "not_configured"}
    assert example_groups <= not_conf
