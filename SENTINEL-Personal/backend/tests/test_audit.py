import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from sentinel.db import Base
from sentinel.audit import record, list_events


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as s:
        yield s


def test_record_and_list_newest_first(session):
    record(session, "praveen", "inventory.reload", "jenkins")
    record(session, "praveen", "settings.change", "ai_endpoint", {"from": "a", "to": "b"})
    events = list_events(session)
    assert [e.action for e in events] == ["settings.change", "inventory.reload"]
    assert events[0].at.tzinfo is not None
    assert events[0].detail == {"from": "a", "to": "b"}


def test_list_events_filters_by_actor(session):
    record(session, "praveen", "a1", "t1")
    record(session, "alice", "a2", "t2")
    events = list_events(session, actor="alice")
    assert len(events) == 1
    assert events[0].actor == "alice"
