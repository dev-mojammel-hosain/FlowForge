"""Internal diagnostics used to prove the boundary honestly.

They exist so the live proof can exercise malformed JSON, a slow request that
is cancelled by the caller and typed validation without inventing a business
endpoint. Loopback only, no side effects, disabled in production configs.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from ..errors import request_id_of

router = APIRouter(prefix="/internal/diagnostics", tags=["internal"])


class EchoRequest(BaseModel):
    message: str = Field(min_length=1, max_length=200)


class EchoResponse(BaseModel):
    message: str
    request_id: str


class SlowResponse(BaseModel):
    delayed_ms: int
    request_id: str


@router.post("/echo", response_model=EchoResponse, summary="Typed JSON echo")
async def echo(payload: EchoRequest, request: Request) -> EchoResponse:
    return EchoResponse(message=payload.message, request_id=request_id_of(request))


@router.get("/slow", response_model=SlowResponse, summary="Delay so a client can cancel")
async def slow(
    request: Request,
    delay_ms: int = Query(default=250, ge=0, le=5000),
) -> SlowResponse:
    await asyncio.sleep(delay_ms / 1000)
    return SlowResponse(delayed_ms=delay_ms, request_id=request_id_of(request))
