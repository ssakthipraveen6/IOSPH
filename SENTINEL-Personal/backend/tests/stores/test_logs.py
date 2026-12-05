from datetime import datetime, timezone

from sentinel.stores.logs import LogQuery, build_search_sql


def test_log_text_is_parameter_not_sql():
    t0 = datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 29, 1, 0, tzinfo=timezone.utc)
    sql, params = build_search_sql(
        LogQuery(
            start=t0,
            end=t1,
            text="x'); DROP TABLE logs;--",
            app=None,
            component=None,
            host=None,
            min_level=None,
        )
    )
    assert "DROP" not in sql
    assert params["text"] == "x'); DROP TABLE logs;--"

    sql2, params2 = build_search_sql(
        LogQuery(
            start=t0,
            end=t1,
            app="jenkins",
            component=None,
            host=None,
            min_level=None,
            text=None,
        )
    )
    assert "ResourceAttributes['sentinel.app']" in sql2
    assert params2["app"] == "jenkins"


def test_min_level_maps_synonyms_and_case_insensitive():
    t0 = datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 29, 1, 0, tzinfo=timezone.utc)
    sql, params = build_search_sql(LogQuery(start=t0, end=t1, min_level="WARNING"))
    assert "upper(SeverityText) IN" in sql
    for lvl in ("WARN", "WARNING", "ERR", "ERROR", "FATAL", "CRITICAL"):
        assert lvl in params["levels"]
    assert "INFO" not in params["levels"]


def test_clickhouse_log_store_failover():
    from sentinel.stores.logs import ClickHouseLogStore

    seen = []

    class FakeResult:
        result_rows = [(datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc), "ERROR", "boom", {}, {})]

    class FakeClient:
        def __init__(self, dsn: str):
            self.dsn = dsn

        def query(self, sql, parameters=None):
            seen.append(self.dsn)
            if "ch1" in self.dsn:
                raise RuntimeError("ch1 down")
            return FakeResult()

    store = ClickHouseLogStore(
        ["https://ch1:8443", "https://ch2:8443"],
        client_factory=lambda dsn, **kw: FakeClient(dsn),
    )
    t0 = datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 29, 1, 0, tzinfo=timezone.utc)
    lines = store.search(LogQuery(start=t0, end=t1))
    assert len(lines) == 1
    assert lines[0].message == "boom"
    assert len(seen) == 2


def test_clickhouse_client_reuse():
    from sentinel.stores.logs import ClickHouseLogStore

    created: list[str] = []

    class FakeResult:
        result_rows = [(datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc), "INFO", "ok", {}, {})]

    class FakeClient:
        def __init__(self, dsn: str):
            self.dsn = dsn

        def query(self, sql, parameters=None):
            return FakeResult()

    def factory(dsn: str, **kw):
        created.append(dsn)
        return FakeClient(dsn)

    store = ClickHouseLogStore(["https://ch1:8443"], client_factory=factory)
    t0 = datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 29, 1, 0, tzinfo=timezone.utc)
    for _ in range(5):
        store.search(LogQuery(start=t0, end=t1))
    assert created == ["https://ch1:8443"]


def test_pattern_counts_sql():
    from sentinel.stores.logs import ClickHouseLogStore

    seen: list[tuple[str, dict]] = []

    class FakeResult:
        result_rows = [(3, 12, datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc), datetime(2026, 11, 29, 1, 0, tzinfo=timezone.utc))]

    class FakeClient:
        def query(self, sql, parameters=None):
            seen.append((sql, dict(parameters or {})))
            return FakeResult()

    store = ClickHouseLogStore(["https://ch1:8443"], client_factory=lambda dsn, **kw: FakeClient())
    t0 = datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 29, 1, 0, tzinfo=timezone.utc)
    t_short = datetime(2026, 11, 29, 0, 45, tzinfo=timezone.utc)

    res = store.pattern_counts(LogQuery(start=t0, end=t1, app="jenkins"), {"oom": "OutOfMemoryError"}, t_short)
    assert len(seen) == 1
    sql, params = seen[0]
    assert "countIf(match(Body, {p_0:String})" in sql
    assert "minIf(Timestamp, match(Body, {p_0:String}))" in sql
    assert params["p_0"] == "OutOfMemoryError"
    assert params["short"] == t_short
    assert res["oom"].count_15m == 3
    assert res["oom"].count_24h == 12
