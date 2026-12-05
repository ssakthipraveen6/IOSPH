from datetime import datetime, timedelta, timezone

from sentinel.forecast import forecast


def test_forecast_hits_limit_on_right_day():
    t0 = datetime(2026, 11, 20, tzinfo=timezone.utc)
    pts = [(t0 + timedelta(days=i), 90.0 + i * 1.0) for i in range(6)]
    res = forecast(pts, horizon_days=30, limit=100.0)
    assert res.hits_limit_at is not None
    assert (res.hits_limit_at.date() - (t0 + timedelta(days=10)).date()).days == 0
    assert res.confidence == "medium"


def test_flat_series_returns_none_and_short_data_is_low_confidence():
    t0 = datetime(2026, 11, 20, tzinfo=timezone.utc)
    flat = [(t0 + timedelta(days=i), 50.0) for i in range(5)]
    assert forecast(flat, horizon_days=30, limit=100.0).hits_limit_at is None

    short = [(t0 + timedelta(hours=i * 12), 80.0 + i) for i in range(4)]
    assert forecast(short, horizon_days=30, limit=100.0).confidence == "low"


def test_slope_per_day_shared_helper():
    from datetime import datetime, timedelta, timezone

    from sentinel.forecast import slope_per_day

    t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert slope_per_day([]) == 0.0
    assert slope_per_day([(t0, 5.0), (t0, 9.0)]) == 0.0
    pts = [(t0 + timedelta(days=i), 40.0 + 2.0 * i) for i in range(5)]
    assert round(slope_per_day(pts), 6) == 2.0
