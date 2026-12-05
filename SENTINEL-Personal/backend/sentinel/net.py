from typing import Any
import httpx

from sentinel.config import Settings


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
        "verify": resolved_verify,
    }
    if auth is not None:
        kwargs["auth"] = auth
    if headers is not None:
        kwargs["headers"] = headers
    if cert is not None:
        kwargs["cert"] = cert
    return httpx.Client(**kwargs)
