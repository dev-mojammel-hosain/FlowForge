"""Preview approval, analysis consent, guarded content and discard under /api/v1.

Every content read re-checks the guard (membership, verified source, current
generation, active approval) and answers a single byte range with private,
non-cacheable headers. Approval and consent are separate persisted decisions.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import accounts, media, sources
from ..auth import Identity
from ..dependencies import active_identity
from ..errors import ApiError, ErrorResponse, request_id_of

router = APIRouter(prefix="/api/v1", tags=["sources"])

NO_STORE = {
    "cache-control": "private, no-store, max-age=0",
    "x-content-type-options": "nosniff",
}


class ApprovalRequest(BaseModel):
    source_generation: int = Field(ge=1)
    plan_revision: int = Field(default=1, ge=1)
    render_sha256: str = Field(pattern="^[a-f0-9]{64}$")


class ApprovalModel(BaseModel):
    asset_id: UUID
    render_sha256: str
    source_generation: int
    plan_revision: int
    state: str
    approved_at: datetime
    revoked_at: datetime | None
    request_id: str


class ConsentRequest(BaseModel):
    decision: Literal["grant", "withdraw"]
    purpose: Literal["analysis"] = "analysis"


class ConsentModel(BaseModel):
    asset_id: UUID
    purpose: str
    revision: int
    state: str
    granted_at: datetime
    withdrawn_at: datetime | None
    request_id: str


class PurgeModel(BaseModel):
    asset_id: UUID
    job_id: UUID
    state: str
    scheduled_at: datetime
    completed_at: datetime | None
    bytes_removed: int
    request_id: str


def _reject(error: Exception) -> ApiError:
    if isinstance(error, accounts.WorkspaceMissing):
        return ApiError(404, "not_found", "Workspace not found.")
    if isinstance(error, accounts.RoleForbidden):
        return ApiError(403, "insufficient_role", "Your role does not allow this change.")
    if isinstance(error, media.MediaError):
        return ApiError(error.status_code, error.code, error.message)
    return ApiError(500, "unexpected", "The request could not be completed.")


@router.post(
    "/workspaces/{workspace_id}/assets/{asset_id}/approve-preview",
    response_model=ApprovalModel,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Approve the immutable original as the preview identity",
)
async def approve_preview(
    workspace_id: UUID,
    asset_id: UUID,
    payload: ApprovalRequest,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> ApprovalModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            view = await sources.approve_preview(
                connection,
                identity.user_id,
                workspace_id,
                asset_id,
                source_generation=payload.source_generation,
                plan_revision=payload.plan_revision,
                render_sha256=payload.render_sha256,
            )
    except Exception as error:  # noqa: BLE001 - mapped to a typed response
        raise _reject(error) from error
    return ApprovalModel(
        asset_id=view.asset_id,
        render_sha256=view.render_sha256,
        source_generation=view.source_generation,
        plan_revision=view.plan_revision,
        state=view.state,
        approved_at=view.approved_at,
        revoked_at=view.revoked_at,
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces/{workspace_id}/assets/{asset_id}/consents",
    response_model=ConsentModel,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Grant or withdraw analysis consent as a separate decision",
)
async def decide_consent(
    workspace_id: UUID,
    asset_id: UUID,
    payload: ConsentRequest,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> ConsentModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            view = await sources.decide_consent(
                connection,
                identity.user_id,
                workspace_id,
                asset_id,
                decision=payload.decision,
                purpose=payload.purpose,
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return ConsentModel(
        asset_id=view.asset_id,
        purpose=view.purpose,
        revision=view.revision,
        state=view.state,
        granted_at=view.granted_at,
        withdrawn_at=view.withdrawn_at,
        request_id=request_id_of(request),
    )



@router.get(
    "/workspaces/{workspace_id}/assets/{asset_id}/content",
    responses={
        200: {"description": "The whole verified source"},
        206: {"description": "The requested byte range"},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        416: {"description": "The range cannot be satisfied"},
    },
    summary="Read the approved source with a fresh scope check per request",
)
async def read_content(
    workspace_id: UUID,
    asset_id: UUID,
    request: Request,
    range_header: str | None = Header(default=None, alias="Range"),
    identity: Identity = Depends(active_identity),
) -> Response:
    settings = request.app.state.settings
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            guard, window = await sources.read_range(
                connection,
                settings,
                identity.user_id,
                workspace_id,
                asset_id,
                range_header=range_header,
            )
    except sources.RangeUnsatisfiable as error:
        return Response(
            status_code=416,
            headers={**NO_STORE, "content-range": f"bytes */{error.size}", "accept-ranges": "bytes"},
        )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error

    length = window.end - window.start + 1
    headers = {
        **NO_STORE,
        "accept-ranges": "bytes",
        "content-length": str(length),
        "content-disposition": 'inline; filename="source.bin"',
    }
    if window.partial:
        headers["content-range"] = f"bytes {window.start}-{window.end}/{window.size}"

    async def guarded_stream():
        # A stream is not user activity and never extends the session. Before each
        # chunk the session is re-checked with server time, so expiry, sign-out or
        # role loss ends the read instead of letting a cached handle keep flowing.
        stream_settings = request.app.state.settings
        for chunk in sources.stream_slice(guard.path, window.start, length):
            async with request.app.state.db.request(user_id=identity.user_id) as connection:
                alive = await accounts.session_valid(
                    connection,
                    identity,
                    idle_seconds=stream_settings.session_idle_seconds,
                    absolute_seconds=stream_settings.session_absolute_seconds,
                )
            if not alive:
                return
            yield chunk

    return StreamingResponse(
        guarded_stream(),
        status_code=206 if window.partial else 200,
        media_type=window.content_type,
        headers=headers,
    )


@router.delete(
    "/workspaces/{workspace_id}/assets/{asset_id}",
    response_model=PurgeModel,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
    summary="Discard a recording, fence access and journal the cleanup",
)
async def discard_asset(
    workspace_id: UUID,
    asset_id: UUID,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> PurgeModel:
    settings = request.app.state.settings
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            purge, locator = await sources.discard_asset(
                connection, identity.user_id, workspace_id, asset_id
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error

    # Files are removed after the fence commits, then the journal records what the
    # cleanup actually did. A failure is reported, never silently swallowed.
    removed = 0
    failure: str | None = None
    try:
        removed = sources.remove_directory(media.asset_directory(settings, locator))
    except OSError as error:
        failure = type(error).__name__
    async with request.app.state.db.request(
        user_id=identity.user_id, workspace_id=workspace_id
    ) as connection:
        final = await sources.finish_purge(
            connection, workspace_id, asset_id, purge.job_id, removed=removed, error=failure
        )
    return PurgeModel(
        asset_id=final.asset_id,
        job_id=final.job_id,
        state=final.state,
        scheduled_at=final.scheduled_at,
        completed_at=final.completed_at,
        bytes_removed=final.bytes_removed,
        request_id=request_id_of(request),
    )
