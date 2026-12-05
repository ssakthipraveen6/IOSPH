from sentinel.slo import SLO, burn


def test_slo_budget_and_fast_burn_alert():
    slo = SLO(app="jenkins", objective=99.9, window_days=30, signal="availability")
    # 30 days = 43200 min; 0.1% budget = 43.2 min; 30 min down leaves ~30.6%
    res = burn(slo, downtime_min=30.0, error_rate_1h=0.0, error_rate_6h=0.0)
    assert 30.0 <= res["budget_left_pct"] <= 32.0
    assert res["fast_alert"] is False

    res_fast = burn(slo, downtime_min=0.0, error_rate_1h=0.015, error_rate_6h=0.0)
    assert res_fast["burn_rate_1h"] == 15.0
    assert res_fast["fast_alert"] is True
