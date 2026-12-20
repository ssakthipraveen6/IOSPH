"""Shared TLS handshake certificate expiry reader (stdlib ``ssl`` only)."""
from __future__ import annotations

from datetime import datetime, timezone
import socket
import ssl


def read_tls_cert_expiry(
    host: str,
    port: int = 443,
    *,
    timeout_s: float = 5.0,
    now: datetime | None = None,
) -> tuple[datetime | None, int | None]:
    """Perform a TLS handshake to ``host:port`` and return ``(not_after, days_left)``.

    Certificate verification is disabled strictly for reading the expiry date (never for data calls).
    Returns ``(None, None)`` if the endpoint is unreachable or sends no parseable ``notAfter``.
    """
    from sentinel.setup_check import is_placeholder

    if not host or is_placeholder(host):
        return None, None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host, port), timeout=timeout_s) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls_sock:
                cert = tls_sock.getpeercert(binary_form=True)
    except (OSError, ssl.SSLError, TimeoutError):
        return None, None

    if not cert:
        return None, None
    from sentinel.secrets.x509_dates import parse_der_certificate_dates

    parsed = parse_der_certificate_dates(cert)
    if parsed is None:
        return None, None
    _, not_after = parsed
    ref = now or datetime.now(timezone.utc)
    days_left = int((not_after - ref).total_seconds() // 86400)
    return not_after, days_left


def read_tls_cert_info(
    host: str,
    port: int = 443,
    *,
    timeout_s: float = 5.0,
) -> dict[str, object] | None:
    """TLS handshake to ``host:port``; the served certificate's dates, CN, serial and SHA-1/256.

    Same rules as ``read_tls_cert_expiry`` (verification off only to read the certificate).
    Returns None when unreachable or unparseable.
    """
    from sentinel.setup_check import is_placeholder

    if not host or is_placeholder(host):
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host, port), timeout=timeout_s) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls_sock:
                der = tls_sock.getpeercert(binary_form=True)
    except (OSError, ssl.SSLError, TimeoutError):
        return None
    if not der:
        return None
    from sentinel.secrets.x509_dates import parse_certificates

    certs = parse_certificates(der)
    return certs[0] if certs else None
