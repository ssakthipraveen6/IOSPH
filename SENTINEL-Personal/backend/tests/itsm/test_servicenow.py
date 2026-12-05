from datetime import datetime, timezone
import httpx
import pytest

from sentinel.itsm.models import IncidentDraft
from sentinel.itsm.servicenow import ItsmUnavailable, ServiceNow


def test_paging_across_two_pages():
    def handler(req: httpx.Request) -> httpx.Response:
        offset = int(req.url.params.get("sysparm_offset", "0"))
        if offset == 0:
            return httpx.Response(
                200,
                json={
                    "result": [
                        {
                            "number": f"CHG00{i}",
                            "cmdb_ci": "CI-1",
                            "short_description": "d",
                            "state": "Implement",
                            "start_date": "2026-11-29 10:00:00",
                            "end_date": "2026-11-29 12:00:00",
                        }
                        for i in range(100)
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "result": [
                    {
                        "number": "CHG100",
                        "cmdb_ci": "CI-1",
                        "short_description": "last",
                        "state": "Closed",
                        "start_date": "2026-11-29 10:00:00",
                        "end_date": "2026-11-29 12:00:00",
                    }
                ]
            },
        )

    sn = ServiceNow(
        "https://snow.local",
        "u",
        "p",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep_fn=lambda _s: None,
    )
    items = sn.changes(["CI-1"], datetime(2026, 11, 20, tzinfo=timezone.utc), datetime(2026, 11, 30, tzinfo=timezone.utc))
    assert len(items) == 101


def test_503_then_200_succeeds_and_three_503s_raise():
    calls = [0]

    def handler(req: httpx.Request) -> httpx.Response:
        calls[0] += 1
        if calls[0] == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"result": []})

    sn = ServiceNow(
        "https://snow.local",
        "u",
        "p",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep_fn=lambda _s: None,
    )
    assert sn.changes(["CI-1"], datetime(2026, 11, 20, tzinfo=timezone.utc), datetime(2026, 11, 30, tzinfo=timezone.utc)) == []

    sn_down = ServiceNow(
        "https://snow.local",
        "u",
        "p",
        http=httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(503))),
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(ItsmUnavailable):
        sn_down.changes(["CI-1"], datetime(2026, 11, 20, tzinfo=timezone.utc), datetime(2026, 11, 30, tzinfo=timezone.utc))


def test_create_incident_posts_assignment_group():
    posted = []

    def handler(req: httpx.Request) -> httpx.Response:
        import json

        if req.method == "GET":
            return httpx.Response(200, json={"result": []})
        posted.append(json.loads(req.content))
        return httpx.Response(201, json={"result": {"number": "INC001", "sys_id": "s1", "state": "New"}})

    sn = ServiceNow(
        "https://snow.local",
        "u",
        "p",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep_fn=lambda _s: None,
    )
    inc = sn.create_incident(
        IncidentDraft(
            short_description="DB down",
            description="details",
            assignment_group="dba-team",
            cmdb_ci="CI-DB",
            priority=1,
            correlation_id="req-1",
        )
    )
    assert inc.number == "INC001"
    assert posted[0]["assignment_group"] == "dba-team"


def test_create_incident_looks_up_correlation_id_first():
    methods = []

    def handler(req: httpx.Request) -> httpx.Response:
        methods.append(req.method)
        return httpx.Response(
            200,
            json={"result": [{"number": "INC00777", "sys_id": "s777", "state": "New"}]},
        )

    sn = ServiceNow(
        "https://snow.local",
        "u",
        "p",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep_fn=lambda _s: None,
    )
    inc = sn.create_incident(
        IncidentDraft("Down", "Body", "ops", "CI-1", 2, correlation_id="req-1-internal")
    )
    assert inc.number == "INC00777"
    assert methods == ["GET"]
