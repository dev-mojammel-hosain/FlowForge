"""Application session commands.

`open` creates or advances the row for the token's session id without extending
the idle window; `revoke` persists a fence. `step-up` records a verified
reauthentication (never a refreshed token) and reports its remaining window.
None of these commands reads workspace data, so all work before a membership
exists.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .. import accounts
from ..accounts import SessionState
from ..auth import Identity
from ..dependencies import current_identity, stepped_up_identity
from ..errors import ApiError, ErrorResponse, request_id_of

router = APIRouter(prefix="/api/v1/session", tags=["session"])

AUTH_HEADERS = {"WWW-Authenticate": "Bearer"}


class SessionResponse(BaseModel):
    session_id: UUID
    user_id: UUID
    status: Literal["active", "revoked", "expired"]
    first_seen_at: datetime
    last_seen_at: datetime
    last_activity_at: datetime
    step_up_at: datetime | None
    revoked_at: datetime | None
    expired_at: datetime | None
    expire_reason: Literal["idle", "absolute"] | None
    idle_expires_at: datetime
    absolute_expires_at: datetime
    request_id: str


class StepUpRequest(BaseModel):
    proof: str = Field(min_length=1, max_length=512)


class StepUpStatus(BaseModel):
    step_up_at: datetime
    expires_at: datetime
    request_id: str


def _respond(state: SessionState, request: Request) -> SessionResponse:
    settings = request.app.state.settings
    return SessionResponse(
        session_id=state.session_id,
        user_id=state.user_id,
        status=state.status,  # type: ignore[arg-type]
        first_seen_at=state.first_seen_at,
        last_seen_at=state.last_seen_at,
        last_activity_at=state.last_activity_at,
        step_up_at=state.step_up_at,
        revoked_at=state.revoked_at,
        expired_at=state.expired_at,
        expire_reason=state.expire_reason,  # type: ignore[arg-type]
        idle_expires_at=state.last_activity_at + timedelta(seconds=settings.session_idle_seconds),
        absolute_expires_at=state.first_seen_at
        + timedelta(seconds=settings.session_absolute_seconds),
        request_id=request_id_of(request),
    )


def _expired(exc: accounts.SessionExpired) -> ApiError:
    code = "session_absolute_expired" if exc.reason == "absolute" else "session_idle_expired"
    return ApiError(
        401,
        code,
        "This session reached its time limit. Sign in again to continue.",
        headers=dict(AUTH_HEADERS),
    )


@router.post(
    "/open",
    response_model=SessionResponse,
    responses={401: {"model": ErrorResponse, "description": "Rejected bearer token"}},
    summary="Open or refresh the application session for this token",
)
async def open_session(request: Request, identity: Identity = Depends(current_identity)) -> SessionResponse:
    settings = request.app.state.settings
    expired_reason: str | None = None
    state: SessionState | None = None
    try:
        async with request.app.state.db.request(user_id=identity.user_id) as connection:
            try:
                state = await accounts.touch_session(
                    connection,
                    identity,
                    activity=False,
                    idle_seconds=settings.session_idle_seconds,
                    absolute_seconds=settings.session_absolute_seconds,
                )
            except accounts.SessionExpired as exc:
                expired_reason = exc.reason
    except accounts.SessionRevoked as exc:
        raise ApiError(
            401,
            "session_revoked",
            "This session was revoked. Sign in again.",
            headers=dict(AUTH_HEADERS),
        ) from exc
    except accounts.SessionUnknown as exc:
        raise ApiError(
            401,
            "invalid_token",
            "Present a current Supabase access token.",
            headers=dict(AUTH_HEADERS),
        ) from exc
    if expired_reason is not None:
        raise _expired(accounts.SessionExpired(expired_reason))
    assert state is not None  # reachable only when no expiry was recorded
    return _respond(state, request)


@router.post(
    "/revoke",
    response_model=SessionResponse,
    responses={401: {"model": ErrorResponse, "description": "Rejected bearer token"}},
    summary="Revoke this session and persist the replay fence",
)
async def revoke_session(request: Request, identity: Identity = Depends(current_identity)) -> SessionResponse:
    try:
        async with request.app.state.db.request(user_id=identity.user_id) as connection:
            state = await accounts.revoke_session(connection, identity)
    except accounts.SessionUnknown as exc:
        raise ApiError(
            401,
            "invalid_token",
            "Present a current Supabase access token.",
            headers=dict(AUTH_HEADERS),
        ) from exc
    return _respond(state, request)


@router.post(
    "/step-up",
    response_model=SessionResponse,
    responses={
        401: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
    summary="Record a verified reauthentication for sensitive actions",
)
async def step_up(
    payload: StepUpRequest,
    request: Request,
    identity: Identity = Depends(current_identity),
) -> SessionResponse:
    verifier = getattr(request.app.state, "reauth", None)
    if verifier is None:
        raise ApiError(
            503,
            "reauth_unavailable",
            "Reauthentication is not configured for this server.",
        )
    if not await verifier.verify(identity, payload.proof):
        raise ApiError(
            401,
            "reauth_failed",
            "Reauthentication failed. Sign in again.",
            headers=dict(AUTH_HEADERS),
        )
    try:
        async with request.app.state.db.request(user_id=identity.user_id) as connection:
            state = await accounts.record_step_up(connection, identity)
    except accounts.SessionRevoked as exc:
        raise ApiError(
            401,
            "session_revoked",
            "This session was revoked. Sign in again.",
            headers=dict(AUTH_HEADERS),
        ) from exc
    except accounts.SessionExpired as exc:
        raise _expired(exc) from exc
    except accounts.SessionUnknown as exc:
        raise ApiError(
            401,
            "invalid_token",
            "Present a current Supabase access token.",
            headers=dict(AUTH_HEADERS),
        ) from exc
    return _respond(state, request)


@router.get(
    "/step-up",
    response_model=StepUpStatus,
    responses={401: {"model": ErrorResponse}},
    summary="Report whether a fresh step-up is present",
)
async def read_step_up(
    request: Request,
    identity: Identity = Depends(stepped_up_identity),
) -> StepUpStatus:
    settings = request.app.state.settings
    async with request.app.state.db.request(user_id=identity.user_id) as connection:
        step_up_at = await accounts.require_step_up(
            connection, identity, step_up_seconds=settings.session_step_up_seconds
        )
    return StepUpStatus(
        step_up_at=step_up_at,
        expires_at=step_up_at + timedelta(seconds=settings.session_step_up_seconds),
        request_id=request_id_of(request),
    )

