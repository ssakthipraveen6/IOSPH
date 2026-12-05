from datetime import datetime, timezone

import httpx
import pytest

from sentinel.inventory.models import AppFile, NodeGroup
from sentinel.packs.endpoints import EndpointError, app_licence, app_version, dig, group_members


def _app(endpoints):
    return AppFile.model_validate({
        "schema": 2, "app": "pc", "name": "Performance Center", "owner_group": "qa", "snow_ci": "X",
        "components": [{"id": "url", "kind": "url", "name": "UI", "owner_group": "qa",
                        "hosts": ["https://pc.example"], "secret": "pc-token"}],
        "endpoints": endpoints,
    })


def _http(routes):
    def handler(req):
        assert req.headers["authorization"] == "Bearer tok"
        return httpx.Response(200, json=routes[req.url.path])
    return httpx.Client(transport=httpx.MockTransport(handler))


class NoPack:
    def version(self, *a):
        return None

    def licence(self, *a):
        return None


def test_dig_reports_the_wrong_field():
    assert dig({"a": [{"b": 3}]}, "a.0.b") == 3
    with pytest.raises(EndpointError, match="'c' not found"):
        dig({"a": {}}, "a.c")


def test_yaml_endpoints_fill_version_licence_and_members():
    app = _app({
        "version": {"app": {"path": "/admin/version", "field": "Version"}},
        "licence": {"path": "/admin/licenses", "expires_field": "0.ExpirationDate", "product": "LRE",
                    "seats_used_field": "0.Used", "seats_total_field": "0.Total"},
        "members": {"lg": {"path": "/admin/hosts", "name_field": "Name", "state_field": "Status",
                           "online_values": ["Idle"], "busy_values": ["Running"]}},
    })
    http = _http({
        "/admin/version": {"Version": "24.1"},
        "/admin/licenses": [{"ExpirationDate": "2099-01-01T00:00:00Z", "Used": 5, "Total": 10}],
        "/admin/hosts": [{"Name": "lg1", "Status": "Idle"}, {"Name": "lg2", "Status": "Running"}, {"Name": "lg3", "Status": "Down"}],
    })
    gs = lambda n: "tok"
    assert app_version(NoPack(), app, http, gs) == {"app": "24.1"}
    lic = app_licence(NoPack(), app, http, gs)
    assert lic.product == "LRE" and lic.seats_used == 5 and lic.seats_total == 10 and lic.days_left > 20000
    group = NodeGroup.model_validate({"id": "lg", "name": "LG", "role": "load_generator", "os": "windows",
                                      "expected_count": 3, "discovery": "pack", "owner_group": "qa"})
    members = group_members(NoPack(), app, group, http, gs)
    assert [(m.name, m.state) for m in members] == [("lg1", "online"), ("lg2", "busy"), ("lg3", "offline")]


def test_without_yaml_endpoints_the_pack_is_used_and_none_is_safe():
    app = _app({})
    assert app_version(NoPack(), app, None, lambda n: "tok") == {}
    assert app_licence(NoPack(), app, None, lambda n: "tok") is None


def test_epoch_milliseconds_expiry():
    app = _app({"licence": {"path": "/l", "expires_field": "exp"}})
    ms = int(datetime(2030, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    lic = app_licence(NoPack(), app, _http({"/l": {"exp": ms}}), lambda n: "tok")
    assert lic.expires_at.year == 2030
