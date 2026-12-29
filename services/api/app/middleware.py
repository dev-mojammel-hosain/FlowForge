"""Request correlation, origin rejection and cancellation-aware logging.

A pure ASGI middleware is used instead of BaseHTTPMiddleware so a client
disconnect reaches the route as asyncio.CancelledError, is logged with the
request id and never turns into a fabricated 500 response.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
import uuid

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import Settings
from .errors import ErrorBody, ErrorResponse

logger = logging.getLogger("flowforge.api")

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
MONITORED_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key.lower() == name:
            return value.decode("latin-1")
    return None


async def _watch_disconnect(receive: Receive, disconnected: asyncio.Event) -> None:
    """Cancel the request when the client really disconnects (bodyless methods only)."""
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            disconnected.set()
            return


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self._allowed = {origin.rstrip("/") for origin in settings.allowed_origins}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        state = scope.setdefault("state", {})
        incoming = _header(scope, b"x-request-id")
        request_id = incoming if incoming and REQUEST_ID_PATTERN.match(incoming) else uuid.uuid4().hex
        state["request_id"] = request_id

        method = scope.get("method", "GET")
        path = scope.get("path", "/")
        has_query = bool(scope.get("query_string"))

        origin = _header(scope, b"origin")
        if origin is not None and origin.rstrip("/") not in self._allowed:
            payload = ErrorResponse(
                error=ErrorBody(code="origin_denied", message="This origin is not allowed to call the local API."),
                request_id=request_id,
            ).model_dump()
            body = json.dumps(payload).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 403,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"x-request-id", request_id.encode("latin-1")),
                        (b"content-length", str(len(body)).encode("latin-1")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            logger.info(
                "request_denied",
                extra={
                    "event": "request_denied",
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                    "status": 403,
                    "has_query": has_query,
                    "code": "origin_denied",
                },
            )
            return

        started = time.perf_counter()
        status = {"value": 500}
        cancelled = {"value": False}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["value"] = int(message.get("status", 500))
                headers = MutableHeaders(scope=message)
                headers["x-request-id"] = request_id
                # Private API reads are never reusable after the session ends; a
                # response that did not set its own policy gets the strictest one.
                if path.startswith("/api/v1") and "cache-control" not in headers:
                    headers["cache-control"] = "no-store"
            await send(message)

        def log_cancelled() -> None:
            logger.info(
                "request_cancelled",
                extra={
                    "event": "request_cancelled",
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    "has_query": has_query,
                },
            )

        monitor: asyncio.Task[None] | None = None
        app_task: asyncio.Task[None] | None = None
        try:
            if method in MONITORED_METHODS:
                # A bodyless request can be watched for a client disconnect
                # without racing the application for body messages.
                disconnected = asyncio.Event()
                monitor = asyncio.create_task(_watch_disconnect(receive, disconnected))
                app_task = asyncio.create_task(self.app(scope, receive, send_wrapper))
                done, _pending = await asyncio.wait({app_task, monitor}, return_when=asyncio.FIRST_COMPLETED)
                if app_task not in done:
                    app_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await app_task
                    cancelled["value"] = True
                    log_cancelled()
                    return
                app_task.result()
            else:
                await self.app(scope, receive, send_wrapper)
        except asyncio.CancelledError:
            cancelled["value"] = True
            log_cancelled()
            raise
        finally:
            if monitor is not None:
                monitor.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await monitor
            if app_task is not None and not app_task.done():
                app_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await app_task
            if not cancelled["value"]:
                logger.info(
                    "request_completed",
                    extra={
                        "event": "request_completed",
                        "request_id": request_id,
                        "method": method,
                        "path": path,
                        "status": status["value"],
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                        "has_query": has_query,
                    },
                )

