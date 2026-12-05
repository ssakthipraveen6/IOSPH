from datetime import datetime, timezone
import pytest

from sentinel.approvals.requests import NotAllowed, Request, approve, emergency_override
from sentinel.auth.roles import Role, SessionUser


def _user(name: str, role: Role) -> SessionUser:
    return SessionUser(username=name, display_name=name, role=role, environments=["prod"])


def test_requester_cannot_approve_own():
    req = Request(id="r1", kind="incident", subject={}, priority=4, risk=None, requested_by="alice")
    with pytest.raises(NotAllowed):
        approve(req, _user("alice", Role.operator), datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc))


def test_same_person_twice_refused_unless_on_list_and_flagged():
    req = Request(id="r1", kind="incident", subject={}, priority=1, risk=None, requested_by="alice")
    now = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)
    req = approve(req, _user("bob", Role.manager), now)
    with pytest.raises(NotAllowed):
        approve(req, _user("bob", Role.manager), now)

    flags = []
    req2 = approve(
        req,
        _user("bob", Role.manager),
        now,
        dual_approval_users={"bob"},
        on_dual_flag=lambda u: flags.append(u),
    )
    assert req2.state == "approved"
    assert flags == ["bob"]


def test_off_hours_skip_notifies_managers():
    outbox = []
    req = Request(id="r1", kind="fix_action", subject={}, priority=None, risk="normal", requested_by="alice")
    now = datetime(2026, 11, 30, 23, 0, tzinfo=timezone.utc)
    req2 = approve(req, _user("bob", Role.operator), now, notify_managers=lambda msg: outbox.append(msg))
    assert req2.state == "approved"
    assert len(outbox) == 1


def test_emergency_override_notifies_managers():
    outbox = []
    req = Request(id="r1", kind="incident", subject={}, priority=1, risk=None, requested_by="alice")
    req2 = emergency_override(
        req,
        _user("bob", Role.operator),
        "Outage",
        notify_managers=lambda msg: outbox.append(msg),
    )
    assert req2.state == "approved"
    assert req2.emergency is True
    assert len(outbox) == 1
