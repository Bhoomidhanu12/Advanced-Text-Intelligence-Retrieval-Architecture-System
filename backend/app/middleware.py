"""Request IDs, access logging and request guards.

Pure ASGI middleware, so streaming (SSE) responses are not buffered.
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from urllib.parse import urlsplit

from app.config import Settings
from app.logging_config import request_id_var

logger = logging.getLogger("app.access")

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_CLIENT_ID = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")
# multipart framing around an upload of exactly max_upload_bytes
_BODY_SLACK = 1024 * 1024


class RequestContextMiddleware:
    """Assigns a request id, returns it in ``X-Request-ID`` and logs one line per request."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        supplied = headers.get(b"x-request-id", b"").decode("latin-1")
        request_id = supplied if _CLIENT_ID.match(supplied) else uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status = 500

        async def send_with_headers(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [
                    *message.get("headers", []),
                    (b"x-request-id", request_id.encode("latin-1")),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                ]
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            # path only: query strings can carry user text
            logger.info(
                "%s %s status=%s duration_ms=%.1f",
                scope["method"],
                scope["path"],
                status,
                (time.perf_counter() - started) * 1000,
            )
            request_id_var.reset(token)


class RequestGuardMiddleware:
    """Rejects unexpected Host headers, cross-site writes and oversized bodies.

    This is not authentication. It stops a web page on another site from using the
    user's browser to reach a local instance (CSRF and DNS rebinding).
    """

    def __init__(self, app, settings: Settings) -> None:
        self.app = app
        self.allowed_hosts = {h.lower() for h in settings.allowed_hosts}
        self.allowed_origins = {o.rstrip("/").lower() for o in settings.cors_origins}
        self.max_body = settings.max_upload_bytes + _BODY_SLACK
        self.max_upload_bytes = settings.max_upload_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get(b"host", "")
        if "*" not in self.allowed_hosts and _hostname(f"//{host}") not in self.allowed_hosts:
            return await _reject(send, 400, "host_not_allowed", "Host header is not allowed (see ALLOWED_HOSTS)")
        origin = headers.get(b"origin")
        if origin and scope["method"] not in _SAFE_METHODS and not self._origin_ok(origin, host):
            return await _reject(send, 403, "origin_not_allowed", "Cross-site requests are not allowed")
        length = headers.get(b"content-length", "")
        if length.isdigit() and int(length) > self.max_body:
            return await _reject(
                send,
                413,
                "file_too_large",
                f"File exceeds provisional max size of {self.max_upload_bytes} bytes",
                {"max_upload_bytes": self.max_upload_bytes, "provisional": True},
            )
        return await self.app(scope, receive, send)

    def _origin_ok(self, origin: str, host: str) -> bool:
        origin = origin.rstrip("/").lower()
        if origin in self.allowed_origins:
            return True
        parts = urlsplit(origin)
        return bool(parts.netloc) and (parts.netloc == host.lower() or parts.hostname in _LOOPBACK)


def _hostname(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


async def _reject(send, status: int, code: str, message: str, details: dict | None = None) -> None:
    logger.warning("Rejected request: %s", code)
    body = json.dumps({"error": {"code": code, "message": message, "details": details or {}}}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})
