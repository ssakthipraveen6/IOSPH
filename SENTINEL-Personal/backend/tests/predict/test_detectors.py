from datetime import datetime, timedelta, timezone

from sentinel.predict.baseline import fit_baseline
from sentinel.predict.detectors import Finding, agreement, cold_start, creep, shift, silence, spike


def test_spike_and_cold_start():
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    hist_14d = [(t0 - timedelta(days=14) + timedelta(hours=i), 20.0 + (i % 3) * 0.2) for i in range(14 * 24 + 1)]
    bl = fit_baseline(hist_14d)

    normal_pts = [(t0 + timedelta(minutes=5 * i), 20.1) for i in range(3)]
    assert spike(bl, normal_pts, z=4.0, windows=3, bad="up") is None

    spike_pts = [(t0 + timedelta(minutes=5 * i), 90.0) for i in range(3)]
    hit = spike(bl, spike_pts, z=4.0, windows=3, bad="up")
    assert hit is not None and hit.detector == "spike"

    hist_24h = [(t0 - timedelta(hours=24) + timedelta(minutes=15 * i), 10.0 + (i % 2) * 0.5) for i in range(96)]
    assert cold_start(hist_24h, [(t0 + timedelta(minutes=5 * i), 40.0) for i in range(3)], z=5.0, windows=3) is not None


def test_creep_rates_and_silence_and_agreement():
    t0 = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    # 1%/day growth over 28d -> should NOT fire at pct_per_day=5.0
    slow = [(t0 + timedelta(days=d), 50.0 + 0.5 * d) for d in range(28)]
    assert creep(slow, pct_per_day=5.0, min_days=7) is None

    # 8%/day growth over 28d -> fires
    fast = [(t0 + timedelta(days=d), 20.0 + 4.0 * d) for d in range(28)]
    hit = creep(fast, pct_per_day=5.0, min_days=7)
    assert hit is not None and hit.detector == "creep"

    # Step shift
    step_pts = [(t0 + timedelta(hours=i), 10.0 if i < 12 else 50.0) for i in range(24)]
    assert shift(step_pts, bad="up") is not None

    # Silence: drops to 10% for 20m -> fires
    sil_pts = [(t0 + timedelta(minutes=5 * i), 10.0) for i in range(5)]
    assert silence(sil_pts, baseline_level=100.0, pct=20.0, minutes=15) is not None
    # Recovers inside 15m -> no silence
    rec_pts = [(t0, 10.0), (t0 + timedelta(minutes=5), 10.0), (t0 + timedelta(minutes=10), 80.0)]
    assert silence(rec_pts, baseline_level=100.0, pct=20.0, minutes=15) is None

    # Agreement across 2 distinct signals within 10m
    f1 = Finding("spike", 5.0, t0, "cpu")
    f2 = Finding("spike", 4.5, t0 + timedelta(minutes=5), "mem")
    ag = agreement({"host-1": [("host.cpu", f1), ("host.mem", f2)]}, minutes=10, min_signals=2)
    assert ag == {"host-1": 2}
