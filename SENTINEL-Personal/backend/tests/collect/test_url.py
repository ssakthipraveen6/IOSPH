from datetime import datetime, timedelta, timezone
import http.server
from pathlib import Path
import ssl
import threading
import httpx
import pytest
import trustme

from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.collect.pollers.url import BreakerOpen, CircuitBreaker, check_url
from sentinel.inventory.models import Component
from sentinel.stores.metrics import Sample


class FakeProbe:
    def __init__(self, timings=None, cert_days=None, error=None):
        self.timings = timings or {"url_dns_ms": 1.0, "url_tcp_ms": 2.0, "url_tls_ms": 3.0}
        self.cert_days = cert_days
        self.error = error

    def measure(self, target, now, ssl_context=None):
        if self.error is not None:
            raise self.error
        return dict(self.timings), self.cert_days


def by_name(samples: list[Sample]) -> dict[str, Sample]:
    return {s.name: s for s in samples}


def test_cert_expiring_in_10_days_is_reported():
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    http = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200, text="ok")))
    comp = Component(id="url", kind="url", name="URL", owner_group="dev", hosts=["https://jenkins.local"])
    s = by_name(check_url(comp, http, now, transport_probe=FakeProbe(cert_days=9.5)))
    assert s["url_up"].value == 1
    assert 9 <= s["url_cert_days_left"].value <= 10


def test_url_timeout_gives_up_zero():
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)

    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    comp = Component(id="url", kind="url", name="URL", owner_group="dev", hosts=["https://jenkins.local"])
    s = by_name(check_url(comp, http, now, transport_probe=FakeProbe()))
    assert s["url_up"].value == 0


def test_401_is_auth_failed_not_down():
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    http = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(401)))
    comp = Component(id="url", kind="url", name="URL", owner_group="dev", hosts=["https://jenkins.local"])
    samples = check_url(comp, http, now, transport_probe=FakeProbe())
    s = by_name(samples)
    assert "url_up" not in s
    assert any(sample.reason == "auth_failed" for sample in samples)


def test_status_codes_and_expect_status():
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    http = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(404)))

    c_default = Component(id="url", kind="url", name="URL", owner_group="dev", hosts=["https://jenkins.local"])
    assert by_name(check_url(c_default, http, now, transport_probe=FakeProbe()))["url_up"].value == 0.0

    c_expect = Component(
        id="url",
        kind="url",
        name="URL",
        owner_group="dev",
        hosts=["https://jenkins.local"],
        expect_status=[404],
    )
    assert by_name(check_url(c_expect, http, now, transport_probe=FakeProbe()))["url_up"].value == 1.0


def test_breaker_opens_after_5_failures_and_skips_target():
    t = [0.0]
    cb = CircuitBreaker(failures_to_open=5, open_for_s=300, clock=lambda: t[0])

    def fail():
        raise RuntimeError("boom")

    for _ in range(5):
        with pytest.raises(RuntimeError):
            cb.call(fail)

    assert cb.state == "open"
    with pytest.raises(BreakerOpen):
        cb.call(lambda: "ok")

    t[0] += 301
    assert cb.state == "half_open"
    assert cb.call(lambda: "ok") == "ok"
    assert cb.state == "closed"


def _run_tls_server(cert):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    cert.configure_cert(ctx)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, port


def test_real_tls_timings_and_bad_certs():
    ca = trustme.CA()
    valid_cert = ca.issue_cert("127.0.0.1", "localhost")
    wrong_name_cert = ca.issue_cert("wrong.example.com")
    expired_cert = ca.issue_cert(
        "127.0.0.1",
        not_after=datetime.now(timezone.utc) - timedelta(days=5),
    )

    with ca.cert_pem.tempfile() as ca_path:
        client_ctx = ssl.create_default_context(cafile=ca_path)
        now = datetime.now(timezone.utc)

        # Valid cert
        srv, port = _run_tls_server(valid_cert)
        try:
            http = httpx.Client(verify=client_ctx, timeout=5.0)
            comp = Component(id="url", kind="url", name="URL", owner_group="dev", hosts=[f"https://127.0.0.1:{port}/"])
            s = by_name(check_url(comp, http, now, ssl_context=client_ctx, breakers=BreakerRegistry()))
            assert s["url_up"].value == 1.0
            assert s["url_dns_ms"].value > 0.0
            assert s["url_tcp_ms"].value > 0.0
            assert s["url_tls_ms"].value > 0.0
            assert s["url_ttfb_ms"].value > 0.0
            assert s["url_cert_days_left"].value > 1.0
        finally:
            srv.shutdown()
            srv.server_close()

        # Wrong-name cert -> tls_error
        srv_w, port_w = _run_tls_server(wrong_name_cert)
        try:
            http = httpx.Client(verify=client_ctx, timeout=5.0)
            comp = Component(id="url", kind="url", name="URL", owner_group="dev", hosts=[f"https://127.0.0.1:{port_w}/"])
            s_w = by_name(check_url(comp, http, now, ssl_context=client_ctx))
            assert s_w["url_up"].value == 0.0
            assert (s_w["url_up"].reason or "").startswith("tls_error:")
        finally:
            srv_w.shutdown()
            srv_w.server_close()

        # Expired cert -> tls_error
        srv_e, port_e = _run_tls_server(expired_cert)
        try:
            http = httpx.Client(verify=client_ctx, timeout=5.0)
            comp = Component(id="url", kind="url", name="URL", owner_group="dev", hosts=[f"https://127.0.0.1:{port_e}/"])
            s_e = by_name(check_url(comp, http, now, ssl_context=client_ctx))
            assert s_e["url_up"].value == 0.0
            assert (s_e["url_up"].reason or "").startswith("tls_error:")
        finally:
            srv_e.shutdown()
            srv_e.server_close()


def test_check_url_opens_breaker_and_emits_breaker_open():
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    comp = Component(id="url", kind="url", name="URL", owner_group="dev", hosts=["https://dead.local"])
    breakers = BreakerRegistry(failures_to_open=5, open_for_s=300)
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)

    for _ in range(5):
        s = by_name(check_url(comp, http, now, breakers=breakers, transport_probe=FakeProbe()))
        assert s["url_up"].value == 0.0
    assert calls == 5

    s6 = by_name(check_url(comp, http, now, breakers=breakers, transport_probe=FakeProbe()))
    assert calls == 5
    assert s6["poller_breaker_open"].value == 1.0
    assert s6["poller_breaker_open"].reason == "breaker_open"


def test_url_py_has_no_test_only_shortcuts():
    src = (Path(__file__).parents[2] / "sentinel" / "collect" / "pollers" / "url.py").read_text(encoding="utf-8")
    assert "MockTransport" not in src
    assert "X-Cert-Days-Left" not in src
