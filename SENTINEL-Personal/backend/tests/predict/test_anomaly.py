from datetime import datetime, timedelta, timezone

from sentinel.predict.anomaly import AnomalyDetector
from sentinel.predict.baseline import Baseline


def test_one_spike_does_not_fire_three_windows_fire():
    bl = Baseline(median={i: 10.0 for i in range(168)}, mad={i: 1.0 for i in range(168)})
    det = AnomalyDetector()
    t0 = datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc)  # Tuesday

    assert det.check("jenkins", "error_rate", bl, t0, 60.0) is None
    assert det.check("jenkins", "error_rate", bl, t0 + timedelta(minutes=5), 10.0) is None

    for k in range(3):
        res = det.check("jenkins", "error_rate", bl, t0 + timedelta(minutes=20 + 5 * k), 60.0)
    assert res is not None
    assert "6" in res.message
    assert "Tuesday" in res.message
    assert "10:00" in res.message
