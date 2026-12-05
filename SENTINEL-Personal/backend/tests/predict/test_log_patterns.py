from datetime import datetime, timedelta, timezone

from sentinel.predict.log_patterns import PatternMiner


def test_lines_differing_only_by_numbers_share_template_and_flags():
    miner = PatternMiner()
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    lines = [
        "Connection timeout to 10.1.2.3 on port 5432",
        "Connection timeout to 10.1.2.4 on port 5433",
    ]
    res = miner.mine("jenkins", lines, now, baselines={})
    assert len(res) == 1
    assert res[0].flag == "new"


def test_surging_requires_5x_and_at_least_20_lines():
    miner = PatternMiner()
    t_old = datetime(2026, 11, 10, 12, 0, tzinfo=timezone.utc)
    miner.mine("jenkins", ["Disk full on /dev/sda1"] * 5, t_old, baselines={})

    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    res_30 = miner.mine("jenkins", ["Disk full on /dev/sda1"] * 30, now, baselines={"Disk full on /dev/sda1": 5.0})
    assert res_30[0].flag == "surging"

    res_6 = miner.mine("jenkins", ["Disk full on /dev/sda2"] * 6, now, baselines={"Disk full on <*>": 1.0})
    assert res_6[0].flag is None
