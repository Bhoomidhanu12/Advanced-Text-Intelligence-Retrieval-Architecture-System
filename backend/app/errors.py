"""Structured application errors."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.redaction import redact_details, redact_text

logger = logging.getLogger(__name__)

_MAX_VALIDATION_ERRORS = 20
_MAX_MESSAGE_CHARS = 300


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                # exception-derived text may carry paths/tokens: redact at the response boundary
                "message": redact_text(exc.message, max_chars=1000),
                "details": redact_details(exc.details),
            }
        },
    )


def _error_body(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details or {}}}


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """422 in the standard envelope. Keeps field/message/type; never echoes submitted input.

    FastAPI's default body includes `input` (the submitted value) and `ctx`; both are dropped so
    secrets or large payloads sent by a client are not reflected back or serialized.
    """
    errors: list[dict[str, Any]] = []
    parts: list[str] = []
    for err in exc.errors()[:_MAX_VALIDATION_ERRORS]:
        loc = [x if isinstance(x, (int, str)) else str(x) for x in err.get("loc", ())]
        msg = str(err.get("msg", "Invalid value"))
        errors.append({"loc": loc, "msg": msg, "type": str(err.get("type", "value_error"))})
        parts.append(f"{'.'.join(str(x) for x in loc) or 'request'}: {msg}")
    message = "Request validation failed: " + "; ".join(parts) if parts else "Request validation failed"
    if len(message) > _MAX_MESSAGE_CHARS:
        message = message[: _MAX_MESSAGE_CHARS - 1] + "…"
    return JSONResponse(
        status_code=422,
        content=_error_body(
            "validation_error",
            message,
            {"errors": errors, "total_errors": len(exc.errors())},
        ),
    )


_HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    413: "payload_too_large",
    415: "unsupported_media_type",
}


async def http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Framework HTTP errors (unknown route, wrong method) in the standard envelope."""
    detail = exc.detail if isinstance(exc.detail, str) and exc.detail else "HTTP error"
    return JSONResponse(
        status_code=exc.status_code,
        content=_error_body(_HTTP_CODES.get(exc.status_code, f"http_{exc.status_code}"), detail),
        headers=getattr(exc, "headers", None),
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Unexpected failure: generic 500. Full traceback goes to the server log only.

    The response carries a request_id so an operator can find the log entry; it never contains
    the exception text, file paths, stack frames, settings or request data.
    """
    request_id = getattr(request.state, "request_id", None) or uuid.uuid4().hex
    logger.error(
        "Unhandled exception request_id=%s %s %s",
        request_id,
        request.method,
        request.url.path,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(
        status_code=500,
        content=_error_body(
            "internal_error",
            "An unexpected error occurred. Reference the request_id when reporting it.",
            {"request_id": request_id},
        ),
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
