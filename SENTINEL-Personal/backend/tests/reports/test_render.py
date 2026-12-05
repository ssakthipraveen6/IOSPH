from datetime import datetime, timezone

from sentinel.reports.render import is_schedule_due, render_report
from sentinel.stores.metrics import StoreUnavailable


def test_report_when_metrics_down_contains_data_unavailable():
    class DownMetrics:
        def instant(self, q):
            raise StoreUnavailable("down")

    pdf_bytes = render_report(
        "weekly",
        "2026-W48",
        {"metrics": DownMetrics(), "apps": ["jenkins"]},
        pdf_fn=lambda html: html.encode("utf-8"),
    )
    assert b"Data unavailable" in pdf_bytes


def test_schedule_in_asia_kolkata_fires_at_0330_utc():
    sched = {"day": 0, "hour": 9, "minute": 0, "timezone": "Asia/Kolkata"}
    # Monday 2026-11-30 03:30 UTC == 09:00 IST
    assert is_schedule_due(sched, datetime(2026, 11, 30, 3, 30, tzinfo=timezone.utc)) is True
    assert is_schedule_due(sched, datetime(2026, 11, 30, 4, 30, tzinfo=timezone.utc)) is False


def test_report_shows_measured_availability_not_a_made_up_number():
    from sentinel.stores.metrics import Sample

    class Metrics:
        def __init__(self):
            self.queries = []

        def instant(self, q):
            self.queries.append(q)
            if 'sentinel_app="jenkins"' in q:
                return [Sample(labels={}, value=0.9876, at=datetime(2026, 11, 29, tzinfo=timezone.utc))]
            return []

    m = Metrics()
    html = render_report("weekly", "2026-W48", {"metrics": m, "apps": ["jenkins", "sonar"]}).decode()
    assert "98.76%" in html
    assert "99.95%" not in html
    assert "no_data" in html  # sonar has no status series
    assert "[7d:5m]" in m.queries[0]


def test_monthly_schedule_fires_once_a_month_not_every_week():
    sched = {"kind": "monthly", "day": 1, "hour": 9, "minute": 0, "timezone": "UTC"}
    assert is_schedule_due(sched, datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)) is True
    # 8 Dec 2026 is the same weekday as 1 Dec; a monthly report must not fire again.
    assert is_schedule_due(sched, datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)) is False
    # Older saved schedules used day 0; treat it as the 1st.
    assert is_schedule_due({**sched, "day": 0}, datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)) is True


def test_report_availability_counts_only_critical_as_down():
    from sentinel.stores.metrics import Sample

    class Metrics:
        def __init__(self):
            self.queries = []

        def instant(self, q):
            self.queries.append(q)
            return [Sample(labels={}, value=1.0, at=datetime(2026, 11, 29, tzinfo=timezone.utc))]

    m = Metrics()
    render_report("weekly", "2026-W48", {"metrics": m, "apps": ["jenkins"]})
    # Maintenance (3) must not count as downtime; only critical (2) does, and disabled (4) is left out.
    assert "== bool 2" in m.queries[0] and "!= 4" in m.queries[0] and "< bool 2" not in m.queries[0]
