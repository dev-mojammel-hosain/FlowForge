"""Dependencies that turn a bearer token into a verified identity.

`current_identity` only verifies the Supabase token. `active_identity` then
proves the application session is open and not revoked before any route (and so
any membership lookup) runs.
"""
from __future__ import annotations

from fastapi import Depends, Request

from . import accounts
from .auth import Identity, TokenError
from .errors import ApiError

BEARER_PREFIX = "bearer "
AUTH_HEADERS = {"WWW-Authenticate": "Bearer"}
READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
SESSION_COMMANDS = frozenset({"/api/v1/session/open", "/api/v1/session/revoke", "/api/v1/session/step-up"})


def is_user_activity(request: Request) -> bool:
    """Only a state-changing user command counts as activity.

    Reads, polling, streams, token refresh and every session command touch
    `last_seen_at` only, so none of them can extend the idle or absolute window.
    """
    if request.method.upper() in READ_METHODS:
        return False
    return request.url.path.rstrip("/") not in SESSION_COMMANDS


def _token_error(exc: TokenError) -> ApiError:
    return ApiError(exc.status_code, exc.code, exc.message, headers=dict(AUTH_HEADERS))


def _expired_error(exc: accounts.SessionExpired) -> ApiError:
    code = "session_absolute_expired" if exc.reason == "absolute" else "session_idle_expired"
    return ApiError(
        401,
        code,
        "This session reached its time limit. Sign in again to continue.",
        headers=dict(AUTH_HEADERS),
    )


async def current_identity(request: Request) -> Identity:
    header = request.headers.get("authorization")
    if not header or not header.lower().startswith(BEARER_PREFIX):
        raise ApiError(
            401,
            "authentication_required",
            "Sign in to continue.",
            headers=dict(AUTH_HEADERS),
        )
    token = header[len(BEARER_PREFIX):].strip()
    if not token:
        raise ApiError(401, "authentication_required", "Sign in to continue.", headers=dict(AUTH_HEADERS))
    try:
        return await request.app.state.tokens.verify(token)
    except TokenError as exc:
        raise _token_error(exc) from exc


async def active_identity(
    request: Request,
    identity: Identity = Depends(current_identity),
) -> Identity:
    settings = request.app.state.settings
    expired_reason: str | None = None
    try:
        async with request.app.state.db.request(user_id=identity.user_id) as connection:
            try:
                await accounts.touch_session(
                    connection,
                    identity,
                    activity=is_user_activity(request),
                    idle_seconds=settings.session_idle_seconds,
                    absolute_seconds=settings.session_absolute_seconds,
                )
            except accounts.SessionExpired as exc:
                # Keep the terminal expiry row; the refusal is raised after the
                # transaction commits, so a rollback cannot erase the decision.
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
        raise _expired_error(accounts.SessionExpired(expired_reason))
    return identity


async def stepped_up_identity(
    request: Request,
    identity: Identity = Depends(active_identity),
) -> Identity:
    """Sensitive routes depend on this: a verified reauthentication within the window."""
    settings = request.app.state.settings
    try:
        async with request.app.state.db.request(user_id=identity.user_id) as connection:
            await accounts.require_step_up(
                connection, identity, step_up_seconds=settings.session_step_up_seconds
            )
    except accounts.StepUpRequired as exc:
        raise ApiError(
            401,
            "step_up_required",
            "Confirm it is you to continue.",
            headers=dict(AUTH_HEADERS),
        ) from exc
    except accounts.SessionUnknown as exc:
        raise ApiError(
            401,
            "invalid_token",
            "Present a current Supabase access token.",
            headers=dict(AUTH_HEADERS),
        ) from exc
    return identity
