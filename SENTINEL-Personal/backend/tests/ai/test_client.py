import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from sentinel.ai.client import AiClient, AiUnavailable
from sentinel.audit import list_events
from sentinel.db import Base


def _session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_audit_holds_redacted_text_and_truncates_context():
    seen_prompt = []

    def handler(req: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(req.content)
        seen_prompt.append(body["messages"][1]["content"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "Check DB pool"}}]})

    sess = _session()
    client = AiClient(
        base_url="https://ai.local/v1",
        model="gpt-oss",
        api_key="k",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    ans = client.complete("explain", "praveen", "sys", "password=Secret123 " + ("a" * 15000), "Why?", session=sess)
    assert ans.text == "Check DB pool"
    assert "[truncated]" in seen_prompt[0]
    assert "Secret123" not in seen_prompt[0]

    events = list_events(sess)
    assert len(events) == 1
    assert "Secret123" not in str(events[0].detail)


def test_timeout_raises_ai_unavailable():
    def handler(_req):
        raise httpx.ReadTimeout("timeout")

    client = AiClient("https://ai.local/v1", "m", "k", http=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(AiUnavailable):
        client.complete("explain", "praveen", "sys", "ctx", "Why?")


def test_complete_messages_caps_size_at_12000_and_redacts():
    sent_payloads = []

    def handler(req: httpx.Request) -> httpx.Response:
        import json

        sent_payloads.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    client = AiClient("https://ai.local/v1", "m", "k", http=httpx.Client(transport=httpx.MockTransport(handler)))
    msgs = [
        {"role": "user", "content": "Check 10.1.2.3"},
        {"role": "tool", "name": "t1", "content": "A" * 10000},
        {"role": "tool", "name": "t2", "content": "B" * 10000},
    ]
    client.complete_messages("ask", "u1", msgs)
    sent_msgs = sent_payloads[0]["messages"]
    total = sum(len(str(m.get("content", ""))) for m in sent_msgs)
    assert total <= 12000
    assert "10.1.2.3" not in str(sent_msgs)
    assert "[truncated]" in str(sent_msgs)
