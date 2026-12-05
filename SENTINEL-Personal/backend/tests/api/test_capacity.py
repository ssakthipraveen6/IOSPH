from datetime import datetime, timedelta, timezone

from sentinel.api.capacity import order_capacity_items


def test_capacity_list_orders_by_hits_limit_at():
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    items = [
        {"target": "nas-1", "hits_limit_at": now + timedelta(days=20)},
        {"target": "disk-1", "hits_limit_at": now + timedelta(days=5)},
        {"target": "nas-2", "hits_limit_at": None},
    ]
    ordered = order_capacity_items(items)
    assert [x["target"] for x in ordered] == ["disk-1", "nas-1", "nas-2"]


def test_capacity_item_uses_shared_forecast_with_confidence():
    from sentinel.api.capacity import _forecast_series
    from sentinel.stores.metrics import Sample

    t0 = datetime(2026, 11, 20, tzinfo=timezone.utc)
    samples = [Sample(labels={}, value=80.0 + i, at=t0 + timedelta(days=i), name="disk_used_pct") for i in range(8)]
    item = _forecast_series("disk_used_pct", ("h1", "/data"), samples, horizon_days=30)
    assert item["slope_pct_per_day"] == 1.0
    assert item["hits_limit_at"].startswith("2026-12-10")
    assert item["confidence"] == "medium"

    full = [Sample(labels={}, value=100.0, at=t0 + timedelta(days=i), name="disk_used_pct") for i in range(3)]
    assert _forecast_series("disk_used_pct", ("h1", "/data"), full, horizon_days=30)["hits_limit_at"] is not None
