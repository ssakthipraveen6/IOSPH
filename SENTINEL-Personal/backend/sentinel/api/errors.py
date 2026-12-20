"""One error body for every handled API error (final plan C4).

Every error answer is ``{"error": <short code>, "detail": <message>, "request_id": <id>}``.
``detail`` keeps FastAPI's own shape (a string, an object, or the list of validation
problems) so existing callers and the UI keep working; ``error`` and ``request_id``
are added so an operator can find the request in the API log.
"""
from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from sentinel.logging_setup import request_id_var

ERROR_CODES: dict[int, str] = {
    400: "bad_request",
    401: "not_signed_in",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "too_large",
    415: "unsupported_media_type",
    422: "invalid_request",
    429: "rate_limited",
    500: "internal_error",
    502: "upstream_error",
    503: "unavailable",
    504: "upstream_timeout",
}


def error_body(status_code: int, detail: Any) -> dict[str, Any]:
    return {
        "error": ERROR_CODES.get(status_code, "client_error" if status_code < 500 else "server_error"),
        "detail": detail,
        "request_id": request_id_var.get(),
    }


async def _http_error(_request: Request, exc: StarletteHTTPException) -> Response:
    headers = getattr(exc, "headers", None)
    if exc.status_code in (204, 304):
        return Response(status_code=exc.status_code, headers=headers)
    return JSONResponse(
        jsonable_encoder(error_body(exc.status_code, exc.detail)),
        status_code=exc.status_code,
        headers=headers,
    )


async def _validation_error(_request: Request, exc: RequestValidationError) -> Response:
    return JSONResponse(jsonable_encoder(error_body(422, exc.errors())), status_code=422)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_error)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _validation_error)  # type: ignore[arg-type]
