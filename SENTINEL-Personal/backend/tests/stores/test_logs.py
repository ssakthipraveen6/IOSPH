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


# --- Final plan F3: level numbers, whole-word search, parallel facets -------------------------


def _q(**kw):
    t0 = datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)
    return LogQuery(start=t0, end=t0.replace(hour=1), **kw)


def test_level_uses_severity_number_with_text_fallback():
    from sentinel.stores.logs import build_where

    where, params = build_where(_q(min_level="warning"))
    assert "SeverityNumber >= {min_sev:UInt8}" in where
    assert "SeverityNumber = 0 AND upper(SeverityText) IN" in where
    assert params["min_sev"] == 13
    assert build_where(_q(min_level="ERROR"))[1]["min_sev"] == 17
    assert build_where(_q(min_level="critical"))[1]["min_sev"] == 21


def test_one_word_is_whole_word_token_search():
    from sentinel.stores.logs import build_where

    where, params = build_where(_q(text="OutOfMemoryError"))
    assert "hasTokenCaseInsensitive(Body, {text:String})" in where
    assert params["text"] == "OutOfMemoryError"


def test_phrase_or_separator_keeps_substring_search():
    from sentinel.stores.logs import build_where

    for text in ("connection refused", "jenkins-oc1", "a_b", "x.y", "ünïcode"):
        where, params = build_where(_q(text=text))
        assert "positionCaseInsensitive(Body, {text:String}) > 0" in where, text
        assert "hasToken" not in where
        assert params["text"] == text


def test_quoted_text_is_substring_without_quotes():
    from sentinel.stores.logs import build_where

    where, params = build_where(_q(text='"err"'))
    assert "positionCaseInsensitive" in where and params["text"] == "err"


def test_body_matches_mirrors_clickhouse_rule():
    from sentinel.stores.logs import body_matches

    assert body_matches("ERROR: boom", "error")
    assert not body_matches("errors here", "error")
    assert body_matches("errors here", '"error"')
    assert body_matches("call jenkins-oc1 failed", "jenkins-oc1")
    assert body_matches("call jenkins-oc1 failed", "oc1")


class _FacetClient:
    def __init__(self, dsn: str, slow: str = "", fail: str = ""):
        self.slow, self.fail = slow, fail

    def query(self, sql, parameters=None):
        import time as _t

        class R:
            result_rows = [("x", 3)]

        if self.fail and self.fail in sql:
            raise RuntimeError("boom")
        if self.slow and self.slow in sql:
            _t.sleep(0.6)
        else:
            _t.sleep(0.2)
        return R()


def _facet_store(monkeypatch, slow="", fail=""):
    from sentinel.stores import logs as logs_mod
    from sentinel.stores.logs import ClickHouseLogStore

    monkeypatch.setattr(logs_mod, "FACET_TIMEOUT_S", 0.45)
    return ClickHouseLogStore(["http://ch1"], client_factory=lambda **kw: _FacetClient(kw["dsn"], slow, fail))


def test_facets_run_in_parallel(monkeypatch):
    import time as _t

    store = _facet_store(monkeypatch)
    t0 = _t.perf_counter()
    out = store.facets(_q())
    assert set(out) == {"app", "component", "host", "level"}
    assert _t.perf_counter() - t0 < 0.6  # 4 x 0.2 s one after another would be 0.8 s


def test_one_slow_facet_leaves_out_only_that_facet(monkeypatch):
    store = _facet_store(monkeypatch, slow="host.name")
    out = store.facets(_q())
    assert "host" not in out and set(out) == {"app", "component", "level"}


def test_all_facets_failing_raises_store_unavailable(monkeypatch):
    import pytest

    from sentinel.stores.metrics import StoreUnavailable

    store = _facet_store(monkeypatch, fail="otel_logs")
    with pytest.raises(StoreUnavailable):
        store.facets(_q())
