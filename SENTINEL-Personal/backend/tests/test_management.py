from datetime import datetime, timedelta, timezone

from sentinel.api.management import compute_management_summary


def test_management_counts_and_mttr():
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    changes = [{"ci": "CI-1", "at": now - timedelta(hours=10)}]
    incidents = [
        {"app": "jenkins", "ci": "CI-1", "started": now - timedelta(hours=5), "resolved": now - timedelta(hours=4), "cause": "jenkins/db"},
        {"app": "jenkins", "ci": "CI-2", "started": now - timedelta(hours=2), "resolved": now - timedelta(hours=0), "cause": "jenkins/db"},
    ]
    res = compute_management_summary("jenkins", changes, incidents)
    assert res["incidents"] == 2
    assert res["changes_followed_by_incident"] == 1
    assert res["mttr_minutes"] == 90.0
