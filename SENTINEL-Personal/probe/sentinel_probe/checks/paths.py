"""Read-only network path probe checks (DNS + TCP + optional TLS, stdlib only)."""
from __future__ import annotations

import socket
import ssl
import time


def check_path(
    host: str,
    port: int,
    *,
    expect: str = "open",
    timeout_s: float = 3.0,
    tls: bool = False,
) -> dict[str, object]:
    """Run DNS resolve + TCP connect check for one connectivity path.

    For ``expect="blocked"``, success means the TCP connection was refused/timed out (no data sent).
    When ``expect="open"`` and ``tls=True``, also performs a TLS handshake to measure ``tls_ms``
    and ``cert_days_left``.
    """
    t0 = time.perf_counter()
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        dns_ms = (time.perf_counter() - t0) * 1000.0
    except OSError as exc:
        dns_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "host": host,
            "port": port,
            "expect": expect,
            "reachable": False,
            "ok": expect == "blocked",
            "dns_ms": dns_ms,
            "connect_ms": 0.0,
            "tls_ms": None,
            "cert_days_left": None,
            "error": str(exc),
        }

    ip = infos[0][4][0]
    t1 = time.perf_counter()
    reachable = False
    err = ""
    tls_ms: float | None = None
    cert_days_left: int | None = None
    tls_ok = True
    try:
        with socket.create_connection((ip, port), timeout=timeout_s) as sock:
            connect_ms = (time.perf_counter() - t1) * 1000.0
            reachable = True
            if tls and expect != "blocked":
                t2 = time.perf_counter()
                try:
                    ctx = ssl.create_default_context()
                    with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                        tls_ms = (time.perf_counter() - t2) * 1000.0
                        cert = ssock.getpeercert()
                        if cert and cert.get("notAfter"):
                            expiry = ssl.cert_time_to_seconds(str(cert["notAfter"]))
                            cert_days_left = int((expiry - time.time()) // 86400)
                except (ssl.SSLError, OSError, ValueError) as exc:
                    tls_ms = (time.perf_counter() - t2) * 1000.0
                    err = str(exc)
                    tls_ok = False
    except OSError as exc:
        connect_ms = (time.perf_counter() - t1) * 1000.0
        err = str(exc)
    ok = (not reachable) if expect == "blocked" else (reachable and tls_ok)
    return {
        "host": host,
        "port": port,
        "expect": expect,
        "reachable": reachable,
        "ok": ok,
        "dns_ms": dns_ms,
        "connect_ms": connect_ms,
        "tls_ms": tls_ms,
        "cert_days_left": cert_days_left,
        "error": err,
    }
