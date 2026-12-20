"""Final plan E5: /api/platform/slos returns measured values only."""
from datetime import datetime, timezone

from sentinel.selfslo import compute, vm_copy_gap
from sentinel.stores.metrics import Sample, StoreUnavailable

NOW = 1_800_000_000.0


def _s(v):
    return [Sample({}, v, datetime.now(timezone.utc))]


def _by_id(rows):
    return {r["id"]: r for r in rows}


def test_measured_values_and_targets():
    answers = {
        "api_availability": _s(99.95),
        "api_p95_ms": _s(1500.0),
        "alert_eval_lag_s": _s(NOW - 45),
        "backup_ok_pct": _s(100.0),
        "audit_chain_ok": _s(1.0),
    }
    rows = _by_id(compute(lambda q: [], {"api_availability": 99.9, "api_p95_ms": "1000", "alert_eval_lag_s": 180},
                          NOW, {"ok": 8, "no_data": 2, "needs_exporter": 0},
                          {"http://vm1": 1000, "http://vm2": 990}, answers=answers))
    assert rows["api_availability"]["value"] == 99.95 and rows["api_availability"]["status"] == "healthy"
    assert rows["api_p95_ms"]["status"] == "warning"  # lower is better, 1500 > 1000
    assert rows["alert_eval_lag_s"]["value"] == 45 and rows["alert_eval_lag_s"]["status"] == "healthy"
    assert rows["assets_reporting_pct"]["value"] == 80.0
    assert rows["vm_copy_gap_pct"]["value"] == 1.0
    assert rows["backup_ok_pct"]["status"] == "no_target"
    assert "target not set" in rows["backup_ok_pct"]["reason"]


def test_never_fake_when_store_down_or_empty():
    def down(q):
        raise StoreUnavailable("down")

    rows = _by_id(compute(down, {"api_availability": 99.9}, NOW, None, {"http://vm1": None, "http://vm2": 5}))
    for r in rows.values():
        assert r["value"] is None, r
        assert r["status"] == "unknown"
        assert r["reason"]
    assert rows["api_availability"]["reason"] == "metrics store not reachable"
    assert "could not read" in rows["vm_copy_gap_pct"]["reason"]
    empty = _by_id(compute(lambda q: [], {}, NOW, {"ok": 0, "no_data": 0, "needs_exporter": 0}, {"http://vm1": 3}))
    assert empty["api_availability"]["reason"] == "no data yet"
    assert empty["vm_copy_gap_pct"]["reason"] == "only one VictoriaMetrics node is configured"
    assert empty["ingest_delay_s"]["value"] is None and empty["ingest_delay_s"]["reason"].startswith("not measured")


def test_placeholder_target_counts_as_not_set_and_nan_is_no_data():
    rows = _by_id(compute(lambda q: _s(float("nan")), {"api_availability": "FILL-99.9"}, NOW, None, {}))
    assert rows["api_availability"]["target"] is None
    assert rows["api_availability"]["reason"] == "no data yet"


def test_vm_copy_gap():
    assert vm_copy_gap({"a": 100, "b": 100}) == (0.0, None)
    assert vm_copy_gap({"a": 0, "b": 0}) == (None, "no series stored yet")
