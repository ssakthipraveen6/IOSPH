from datetime import datetime, timedelta, timezone

from sentinel.maintenance import MaintenanceWindow, is_in_maintenance


def test_maintenance_window_scope_matching():
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)
    win = MaintenanceWindow("w1", {"app": "jenkins"}, t0, t0 + timedelta(hours=1), "upgrade", "admin")
    assert is_in_maintenance("jenkins/db", [win]) is True
    assert is_in_maintenance("artifactory/db", [win]) is False
