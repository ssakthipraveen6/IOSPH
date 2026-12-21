import os
import ssl
from typing import Any

import httpx

from sentinel.config import Settings


def tls_context(verify: Any = True, cert: Any = None) -> ssl.SSLContext | bool:
    """One SSL context for a CA bundle path and/or a client certificate.

    httpx 0.28+ deprecated ``verify=<path>`` and ``cert=...``, and when both are given it returns
    early from the CA-path branch and silently DROPS the client certificate. CyberArk CCP then
    refuses the call (mutual TLS), so every secret fails. Building the context here keeps the
    client certificate on every httpx version. Without a client certificate, True/False are
    passed through unchanged (httpx's own default trust store / no verification).
    """
    if cert is None and not isinstance(verify, str):
        return verify
    if verify is False:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    elif isinstance(verify, ssl.SSLContext):
        ctx = verify
    elif isinstance(verify, str) and verify:
        ctx = ssl.create_default_context(capath=verify) if os.path.isdir(verify) else ssl.create_default_context(cafile=verify)
    else:
        import certifi  # httpx dependency; same default trust store httpx uses

        ctx = ssl.create_default_context(cafile=certifi.where())
    if cert is not None:
        if isinstance(cert, str):
            ctx.load_cert_chain(cert)
        else:
            ctx.load_cert_chain(*cert)
    return ctx


def make_client(
    settings: Settings | None = None,
    timeout: float | httpx.Timeout = 10.0,
    auth: Any = None,
    headers: dict[str, str] | None = None,
    cert: Any = None,
    verify: Any = None,
) -> httpx.Client:
    """Create a synchronous httpx.Client with verified TLS."""
    resolved_verify: Any = verify
    if resolved_verify is None:
        resolved_verify = (settings.ca_bundle or True) if settings is not None else True
    kwargs: dict[str, Any] = {
        "timeout": timeout,
        "verify": tls_context(resolved_verify, cert),
    }
    if auth is not None:
        kwargs["auth"] = auth
    if headers is not None:
        kwargs["headers"] = headers
    return httpx.Client(**kwargs)
