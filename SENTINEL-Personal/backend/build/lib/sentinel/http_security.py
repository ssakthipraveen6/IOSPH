from __future__ import annotations

from typing import Any


def _has_header(headers: list[tuple[bytes, bytes]], name_lower: bytes) -> bool:
    return any(k.lower() == name_lower for k, _ in headers)


class SecurityHeadersMiddleware:
    """Pure ASGI middleware that attaches standard HTTP security headers to every response."""

    def __init__(self, app: Any, is_prod: bool = False) -> None:
        self.app = app
        self.is_prod = is_prod

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        is_https = self.is_prod or scope.get("scheme") == "https"

        async def send_with_headers(message: dict) -> None:
            if message.get("type") == "http.response.start":
                headers: list[tuple[bytes, bytes]] = list(message.get("headers") or [])
                if not _has_header(headers, b"x-content-type-options"):
                    headers.append((b"x-content-type-options", b"nosniff"))
                if not _has_header(headers, b"x-frame-options"):
                    headers.append((b"x-frame-options", b"DENY"))
                if not _has_header(headers, b"referrer-policy"):
                    headers.append((b"referrer-policy", b"same-origin"))
                if is_https and not _has_header(headers, b"strict-transport-security"):
                    headers.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)
