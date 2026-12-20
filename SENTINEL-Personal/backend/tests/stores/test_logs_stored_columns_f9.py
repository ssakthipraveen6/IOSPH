"""F9: stored app/component/host columns and the 1-minute volume rollup (with safe fallbacks).

The end-to-end equality (rollup + edges == counting otel_logs) was checked on a real
replicated ClickHouse 23.3 cluster; these tests pin the choices the store makes.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re

from sentinel.config import Settings
from sentinel.readiness import SOURCES, Evidence, _data_state
from sentinel.stores.logs import (
    LEVEL_SYNONYMS,
    SEVERITY_NUMBER_MIN,
    ClickHouseLogStore,
    LogQuery,
    build_where,
)
from sentinel.stores.metrics import StoreUnavailable

SQL_DIR = Path(__file__).resolve().parents[3] / "infra" / "pre-req" / "03-clickhouse-rhel" / "sql"
NOW = datetime(2026, 12, 20, 12, 0, 30, tzinfo=timezone.utc)
SINCE = datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc)


class Result:
    def __init__(self, rows):
        self.result_rows = rows


class Client:
    def __init__(self, columns=True, rollup=True, since=SINCE, fail_schema=False):
        self.columns, self.rollup, self.since, self.fail_schema = columns, rollup, since, fail_schema
        self.sql: list[str] = []

    def query(self, sql, parameters=None):
        self.sql.append(sql)
        if "system.columns" in sql:
            if self.fail_schema:
                raise RuntimeError("no access")
            rows = [("otel_logs", c) for c in ("app", "component", "host")] if self.columns else []
            if self.rollup:
                rows.append(("otel_logs_volume_1m", "lines"))
            return Result(rows)
        if "min(minute), count()" in sql:
            return Result([(self.since, 1)] if self.since else [(datetime(1970, 1, 1), 0)])
        if "otel_logs_volume_1m" in sql:
            return Result([(datetime(2026, 12, 20, 11, 50), 100), (datetime(2026, 12, 20, 11, 55), 50)])
        if "toStartOfInterval(Timestamp" in sql:
            return Result([(datetime(2026, 12, 20, 11, 30), 7), (datetime(2026, 12, 20, 11, 55), 1)])
        return Result([])


def store(client, flag=True):
    return ClickHouseLogStore(["http://ch1"], client_factory=lambda **kw: client, stored_columns=flag)


def test_build_where_uses_plain_columns_only_when_asked():
    q = LogQuery(start=NOW - timedelta(hours=1), end=NOW, app="jenkins", component="api", host="h1", components=["api"])
    plain, _ = build_where(q, stored=True)
    mapped, _ = build_where(q)
    assert "app = {app:String}" in plain and "host = {host:String}" in plain and "component IN" in plain
    assert "ResourceAttributes" not in plain
    assert "ResourceAttributes['sentinel.app'] = {app:String}" in mapped


def test_flag_off_never_touches_the_additions():
    c = Client()
    s = store(c, flag=False)
    s.volume(LogQuery(start=NOW - timedelta(hours=1), end=NOW), 60)
    s.search(LogQuery(start=NOW - timedelta(hours=1), end=NOW, app="x"))
    assert not any("system.columns" in q or "volume_1m" in q for q in c.sql)
    assert all("ResourceAttributes['sentinel.app']" in q for q in c.sql if "{app:String}" in q)


def test_volume_adds_rollup_minutes_and_raw_edges():
    c = Client()
    out = store(c).volume(LogQuery(start=NOW - timedelta(hours=1), end=NOW, app="jenkins", min_level="warn"), 300)
    assert out == [
        (datetime(2026, 12, 20, 11, 30, tzinfo=timezone.utc), 7),
        (datetime(2026, 12, 20, 11, 50, tzinfo=timezone.utc), 100),
        (datetime(2026, 12, 20, 11, 55, tzinfo=timezone.utc), 51),
    ]
    rollup = next(q for q in c.sql if "FROM sentinel.otel_logs_volume_1m WHERE" in q)
    assert "app = {app:String}" in rollup and "sev >= {min_sev:UInt8}" in rollup
    edge = next(q for q in c.sql if "toStartOfInterval(Timestamp" in q)
    assert "Timestamp < {m0:DateTime} OR Timestamp >= {m1:DateTime}" in edge


def test_rollup_window_starts_at_its_first_minute_and_skips_partial_minutes():
    s = store(Client())
    q = LogQuery(start=datetime(2026, 12, 20, 10, 0, 10, tzinfo=timezone.utc), end=NOW)
    assert s._volume_rollup_window(q, 60) == (SINCE, datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc))
    q2 = LogQuery(start=datetime(2026, 12, 20, 11, 30, 1, tzinfo=timezone.utc), end=NOW)
    assert s._volume_rollup_window(q2, 60)[0] == datetime(2026, 12, 20, 11, 31, tzinfo=timezone.utc)


def test_rollup_not_used_for_text_host_odd_step_missing_table_or_no_data():
    base = dict(start=NOW - timedelta(hours=1), end=NOW)
    s = store(Client())
    assert s._volume_rollup_window(LogQuery(**base, text="boom"), 60) is None
    assert s._volume_rollup_window(LogQuery(**base, host="h1"), 60) is None
    assert s._volume_rollup_window(LogQuery(**base), 30) is None
    assert s._volume_rollup_window(LogQuery(**base, min_level="loud"), 60) is None
    assert store(Client(rollup=False))._volume_rollup_window(LogQuery(**base), 60) is None
    assert store(Client(since=None))._volume_rollup_window(LogQuery(**base), 60) is None
    tiny = LogQuery(start=NOW - timedelta(seconds=20), end=NOW)
    assert s._volume_rollup_window(tiny, 60) is None


def test_missing_columns_or_failed_check_fall_back_to_map_lookups():
    for c in (Client(columns=False), Client(fail_schema=True)):
        s = store(c)
        assert s.uses_stored_columns() is False
        s.search(LogQuery(start=NOW - timedelta(hours=1), end=NOW, app="x"))
        assert "ResourceAttributes['sentinel.app'] = {app:String}" in c.sql[-1]
    c = Client()
    s = store(c)
    s.search(LogQuery(start=NOW - timedelta(hours=1), end=NOW, app="x"))
    s.search(LogQuery(start=NOW - timedelta(hours=1), end=NOW, app="x"))
    assert sum("system.columns" in q for q in c.sql) == 1, "schema check is cached"
    assert "app = {app:String}" in c.sql[-1]


def test_rollup_failure_raises_store_unavailable_like_other_queries():
    class Broken(Client):
        def query(self, sql, parameters=None):
            if "FROM sentinel.otel_logs_volume_1m WHERE" in sql:
                raise RuntimeError("node down")
            return super().query(sql, parameters)

    try:
        store(Broken()).volume(LogQuery(start=NOW - timedelta(hours=1), end=NOW), 60)
    except StoreUnavailable:
        pass
    else:
        raise AssertionError("expected StoreUnavailable")


def _sql(name):
    return (SQL_DIR / name).read_text(encoding="utf-8")


def test_sql_files_are_rerunnable_and_cluster_wide():
    for name in ("otel-logs-columns.sql", "otel-logs-volume-1m.sql"):
        text = re.sub(r"--[^\n]*", "", _sql(name))
        statements = [s.strip() for s in text.split(";") if s.strip()]
        assert statements
        for st in statements:
            assert "ON CLUSTER sentinel" in st, st[:60]
            for clause in re.findall(r"\b(ADD COLUMN|ADD INDEX|CREATE TABLE|CREATE MATERIALIZED VIEW)\b", st):
                assert re.search(clause + r" IF NOT EXISTS", st), (clause, st[:80])
    assert _sql("otel-logs-volume-1m.sql").count("__SINCE__") == 1


def test_rollup_levels_match_the_store_rules():
    sql = _sql("otel-logs-volume-1m.sql")
    for level, synonyms in LEVEL_SYNONYMS.items():
        band = SEVERITY_NUMBER_MIN[level]
        quoted = ", ".join(f"'{x}'" for x in synonyms)
        assert f"upper(SeverityText) IN ({quoted}), {band}" in sql, level
        assert f"SeverityNumber >= {band}, {band}" in sql, level


def test_apply_script_creates_rollup_before_columns_and_checks_time():
    sh = (SQL_DIR / "apply-otel-logs-additions.sh").read_text(encoding="utf-8")
    assert sh.index("otel-logs-volume-1m.sql") < sh.index("otel-logs-columns.sql")
    assert "SINCE_DELAY_MIN" in sh and ">= since_s" in sh
    assert "set -euo pipefail" in sh


def test_readiness_flags_setting_on_without_additions():
    src = next(s for s in SOURCES if s.id == "logs")
    ev = Evidence(log_apps={"jenkins": 5}, log_schema={"enabled": True, "columns": False, "rollup": False})
    state, reason, _ = _data_state(src, "jenkins", ev, NOW.timestamp())
    assert state == "not_configured" and "apply-otel-logs-additions.sh" in reason
    ev.log_schema = {"enabled": True, "columns": True, "rollup": True}
    assert _data_state(src, "jenkins", ev, NOW.timestamp())[0] == "ok"
    ev.log_schema = {"enabled": False, "columns": False, "rollup": False}
    assert _data_state(src, "jenkins", ev, NOW.timestamp())[0] == "ok"
    assert Settings().logs_stored_columns is False
