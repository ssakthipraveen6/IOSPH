from datetime import datetime, timedelta, timezone
import pytest

from sentinel.predict.baseline import NotEnoughHistory, change_points, fit_baseline, score


def test_13_days_raises_not_enough_history():
    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    pts = [(t0 + timedelta(hours=i), 10.0) for i in range(13 * 24)]
    with pytest.raises(NotEnoughHistory):
        fit_baseline(pts)


def test_median_scores_zero():
    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    pts = [(t0 + timedelta(hours=i), 10.0 + (i % 3)) for i in range(15 * 24)]
    bl = fit_baseline(pts)
    assert score(bl, t0, bl.median[0]) == 0.0


def test_change_points_detects_step_and_ignores_flat():
    t0 = datetime(2026, 11, 29, 0, 0, tzinfo=timezone.utc)
    flat = [(t0 + timedelta(minutes=5 * i), 100.0 + (i % 2)) for i in range(30)]
    assert change_points(flat, threshold=5.0, drift=0.5) == []

    step = [(t0 + timedelta(minutes=5 * i), 100.0 if i < 15 else 300.0) for i in range(30)]
    cps = change_points(step, threshold=5.0, drift=0.5)
    assert len(cps) >= 1
    assert abs((cps[0] - (t0 + timedelta(minutes=5 * 15))).total_seconds()) <= 15 * 60
