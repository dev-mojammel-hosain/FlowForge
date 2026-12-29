"""Typed error envelope and exception handlers.

Every failure leaves the service as one JSON shape:
    {"error": {"code", "message", "field_issues": [...]}, "request_id": "..."}
Internal exception text, SQL and credentials are never placed in a response.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("flowforge.api")

INTERNAL_MESSAGE = "An unexpected error occurred."


class FieldIssue(BaseModel):
    field: str
    code: str
    message: str


class ErrorBody(BaseModel):
    code: str
    message: str
    field_issues: list[FieldIssue] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    error: ErrorBody
    request_id: str


class ApiError(Exception):
    """A deliberate, typed failure that becomes a normalized response."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        field_issues: list[FieldIssue] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.field_issues = field_issues or []
        self.headers = headers or {}


def request_id_of(request: Request) -> str:
    return str(getattr(request.state, "request_id", "unknown"))


def error_response(
    status_code: int,
    request_id: str,
    code: str,
    message: str,
    field_issues: list[FieldIssue] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    payload = ErrorResponse(
        error=ErrorBody(code=code, message=message, field_issues=field_issues or []),
        request_id=request_id,
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump(), headers=headers)


def _issues_from(exc: RequestValidationError) -> tuple[list[FieldIssue], bool]:
    issues: list[FieldIssue] = []
    malformed_json = False
    for error in exc.errors():
        raw_loc: Any = error.get("loc", ())
        loc = [str(part) for part in raw_loc if part != "body"] if isinstance(raw_loc, (list, tuple)) else []
        code = str(error.get("type", "invalid"))
        if code == "json_invalid":
            malformed_json = True
        issues.append(
            FieldIssue(
                field=".".join(loc) or "body",
                code=code,
                message=str(error.get("msg", "Invalid value")),
            )
        )
    return issues, malformed_json


async def api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiError):  # pragma: no cover - registration guards this
        raise exc
    return error_response(
        exc.status_code,
        request_id_of(request),
        exc.code,
        exc.message,
        exc.field_issues,
        exc.headers,
    )


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):  # pragma: no cover - registration guards this
        raise exc
    issues, malformed_json = _issues_from(exc)
    if malformed_json:
        return error_response(
            400,
            request_id_of(request),
            "json_invalid",
            "Request body is not valid JSON.",
            issues,
        )
    return error_response(
        422,
        request_id_of(request),
        "validation_failed",
        "Request validation failed.",
        issues,
    )


async def http_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):  # pragma: no cover - registration guards this
        raise exc
    code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, f"http_{exc.status_code}")
    message = "Resource not found." if exc.status_code == 404 else "The request could not be served."
    return error_response(exc.status_code, request_id_of(request), code, message)


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "unhandled_error",
        extra={"event": "unhandled_error", "request_id": request_id_of(request), "code": type(exc).__name__},
    )
    return error_response(500, request_id_of(request), "internal_error", INTERNAL_MESSAGE)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
