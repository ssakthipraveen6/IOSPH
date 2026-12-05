import httpx

from sentinel.smoke import run_smoke


def test_run_smoke_passes_on_healthy_server():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/livez":
            return httpx.Response(200, json={"status": "ok"})
        if req.url.path == "/readyz":
            return httpx.Response(200, json={"status": "ok", "db": True})
        if req.url.path == "/api/ping":
            return httpx.Response(200, json={"status": "ok"})
        if req.url.path == "/api/apps":
            return httpx.Response(401)
        return httpx.Response(200, text="<html><body>SENTINEL</body></html>")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    checks = run_smoke("https://sentinel.local:8443", http)
    assert all(c.ok for c in checks), checks


def test_run_smoke_fails_if_auth_open_or_readyz_503():
    def bad_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/readyz":
            return httpx.Response(503, json={"status": "not_ready"})
        if req.url.path == "/api/apps":
            return httpx.Response(200, json={"apps": []})
        return httpx.Response(200, json={"status": "ok"})

    http = httpx.Client(transport=httpx.MockTransport(bad_handler))
    checks = run_smoke("https://sentinel.local:8443", http)
    by_name = {c.name: c for c in checks}
    assert not by_name["readyz"].ok
    assert not by_name["auth_enforced"].ok
