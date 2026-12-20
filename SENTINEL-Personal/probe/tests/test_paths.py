"""Tests for probe network path checks including optional TLS (D1.1)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import socket
import ssl
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sentinel_probe.checks import paths


class _DummySock:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _patch_dns_and_tcp(monkeypatch, *, fail_connect: bool = False):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))],
    )

    def fake_conn(addr, timeout=3.0):
        if fail_connect:
            raise OSError("connection refused")
        return _DummySock()

    monkeypatch.setattr(socket, "create_connection", fake_conn)


def test_check_path_open_with_tls_measures_handshake_and_cert_days(monkeypatch):
    _patch_dns_and_tcp(monkeypatch)
    future = datetime.now(timezone.utc) + timedelta(days=45, hours=12)
    not_after = future.strftime("%b %d %H:%M:%S %Y GMT")

    class _FakeSSLSock(_DummySock):
        def getpeercert(self):
            return {"notAfter": not_after}

    class _FakeCtx:
        def wrap_socket(self, sock, server_hostname=None):
            assert server_hostname == "api.internal"
            return _FakeSSLSock()

    monkeypatch.setattr(ssl, "create_default_context", lambda: _FakeCtx())
    res = paths.check_path("api.internal", 443, expect="open", tls=True)
    assert res["ok"] is True
    assert res["reachable"] is True
    assert isinstance(res["tls_ms"], float)
    assert res["cert_days_left"] == 45


def test_check_path_open_with_tls_error_marks_not_ok(monkeypatch):
    _patch_dns_and_tcp(monkeypatch)

    class _BadCtx:
        def wrap_socket(self, sock, server_hostname=None):
            raise ssl.SSLError("certificate verify failed")

    monkeypatch.setattr(ssl, "create_default_context", lambda: _BadCtx())
    res = paths.check_path("bad-tls.internal", 443, expect="open", tls=True)
    assert res["reachable"] is True
    assert res["ok"] is False
    assert isinstance(res["tls_ms"], float)
    assert res["cert_days_left"] is None
    assert "certificate verify failed" in str(res["error"])


def test_check_path_blocked_never_uses_tls(monkeypatch):
    _patch_dns_and_tcp(monkeypatch, fail_connect=False)

    def _forbidden_ssl():
        raise AssertionError("ssl must not be called for expect='blocked'")

    monkeypatch.setattr(ssl, "create_default_context", _forbidden_ssl)
    res = paths.check_path("seg.internal", 443, expect="blocked", tls=True)
    assert res["reachable"] is True
    assert res["ok"] is False
    assert res["tls_ms"] is None
    assert res["cert_days_left"] is None


def test_check_path_open_without_tls_skips_ssl(monkeypatch):
    _patch_dns_and_tcp(monkeypatch)

    def _forbidden_ssl():
        raise AssertionError("ssl must not be called when tls=False")

    monkeypatch.setattr(ssl, "create_default_context", _forbidden_ssl)
    res = paths.check_path("plain.internal", 8080, expect="open", tls=False)
    assert res["ok"] is True
    assert res["tls_ms"] is None
    assert res["cert_days_left"] is None
