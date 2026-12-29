"""Internal liveness and readiness probes.

These are separate from the operator API under /api/v1: they describe the
process and its database, never business state, and they expose no resource.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from ..config import SERVICE_NAME, SERVICE_VERSION
from ..errors import ApiError, ErrorResponse, request_id_of

router = APIRouter(prefix="/internal/health", tags=["internal"])


class LiveStatus(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    request_id: str


class ReadyStatus(BaseModel):
    status: Literal["ready"]
    database: Literal["ok"]
    service: str
    version: str
    request_id: str


@router.get("/live", response_model=LiveStatus, summary="Internal process liveness")
async def live(request: Request) -> LiveStatus:
    return LiveStatus(
        status="ok",
        service=SERVICE_NAME,
        version=SERVICE_VERSION,
        request_id=request_id_of(request),
    )


@router.get(
    "/ready",
    response_model=ReadyStatus,
    responses={503: {"model": ErrorResponse, "description": "The local database is unreachable"}},
    summary="Internal readiness including the database",
)
async def ready(request: Request) -> ReadyStatus:
    database = request.app.state.db
    if not await database.ping():
        raise ApiError(503, "database_unavailable", "The local database is not reachable.")
    return ReadyStatus(
        status="ready",
        database="ok",
        service=SERVICE_NAME,
        version=SERVICE_VERSION,
        request_id=request_id_of(request),
    )
