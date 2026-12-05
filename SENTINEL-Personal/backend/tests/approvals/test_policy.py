from datetime import datetime, timezone
import pytest

from sentinel.approvals.policy import required_approvals
from sentinel.approvals.requests import Request


@pytest.mark.parametrize(
    "kind,prio,risk,hour,expected",
    [
        ("incident", 1, None, 10, ["operator", "manager"]),
        ("incident", 4, None, 10, ["operator"]),
        ("fix_action", None, "normal", 10, ["operator", "manager"]),
        ("fix_action", None, "normal", 23, ["operator"]),
        ("fix_action", None, "low", 10, ["operator"]),
    ],
)
def test_required_approvals(kind, prio, risk, hour, expected):
    req = Request(id="r1", kind=kind, subject={}, priority=prio, risk=risk, requested_by="alice")
    now = datetime(2026, 11, 30, hour, 0, tzinfo=timezone.utc)  # Monday
    assert required_approvals(req, now, "UTC", {}) == expected
