import httpx

from sentinel.api import platform


def test_node_up_checks_each_node(monkeypatch):
    calls = []

    def fake_get(url, auth=None, timeout=None):
        calls.append((url, auth))
        if "8124" in url:
            raise httpx.ConnectError("refused")
        return httpx.Response(200)

    monkeypatch.setattr(httpx, "get", fake_get)
    assert platform._node_up("http://ch1:8123", "/ping") is True
    assert platform._node_up("http://ch2:8124", "/ping") is False
    assert platform._node_up("http://vm:8428/", "/health", ("sentinel", "pw")) is True
    assert calls[-1] == ("http://vm:8428/health", ("sentinel", "pw"))
