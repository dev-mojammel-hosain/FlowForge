"""Private import submission routes under /api/v1.

Only an explicit, affirmative `send` with `authorized: true` reaches the sink.
A `discard` decision is answered and removes nothing; it never calls the sink.
Every response states that inference was not requested.
"""
from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import accounts, imports
from ..auth import Identity
from ..dependencies import active_identity
from ..errors import ApiError, ErrorResponse, request_id_of

router = APIRouter(prefix="/api/v1", tags=["imports"])


class SubmissionRequest(BaseModel):
    """Metadata only. Extra keys are refused, so a media field cannot sneak in."""

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1, le=imports.MAX_DECLARED_BYTES)
    duration_ms: int | None = Field(default=None, ge=0, le=86_400_000)
    content_type: str
    decision: Literal["send", "discard"]
    authorized: bool = False
    purpose: Literal["preview"] = "preview"

    @field_validator("filename")
    @classmethod
    def _filename_shape(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned == "" or "/" in cleaned or "\\" in cleaned or "\x00" in cleaned:
            raise ValueError("Use the file's own name.")
        return cleaned

    @field_validator("content_type")
    @classmethod
    def _supported_type(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in imports.ALLOWED_CONTENT_TYPES:
            raise ValueError("Choose one supported recording type.")
        return cleaned


class SubmissionResponse(BaseModel):
    submitted: bool
    submission_id: UUID | None
    inference_state: str
    purpose: str
    reason: str | None
    request_id: str


def _sink_for(request: Request, settings: Any) -> imports.DevSink:
    if settings.env == "production":
        raise ApiError(404, "not_found", "Not found.")
    sink = getattr(request.app.state, "import_sink", None)
    if not isinstance(sink, imports.DevSink):
        sink = imports.DevSink()
        request.app.state.import_sink = sink
    return sink


@router.post(
    "/workspaces/{workspace_id}/imports/submissions",
    response_model=SubmissionResponse,
    status_code=202,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Submit import metadata after an affirmative, authorized decision",
)
async def submit_import(
    workspace_id: UUID,
    payload: SubmissionRequest,
    request: Request,
    response: Response,
    identity: Identity = Depends(active_identity),
) -> SubmissionResponse:
    settings = request.app.state.settings
    sink = _sink_for(request, settings)

    async with request.app.state.db.request(user_id=identity.user_id, workspace_id=workspace_id) as connection:
        role = await accounts._membership_role(connection, workspace_id, identity.user_id)
    if role is None:
        raise ApiError(404, "not_found", "Workspace not found.")
    if role not in imports.BUILDER_ROLES:
        raise ApiError(403, "insufficient_role", "Only a builder or above may submit an import.")

    if payload.decision == "discard":
        response.status_code = 200
        return SubmissionResponse(
            submitted=False,
            submission_id=None,
            inference_state="not_requested",
            purpose=payload.purpose,
            reason="discarded",
            request_id=request_id_of(request),
        )

    if not payload.authorized:
        raise ApiError(
            403,
            "authorization_required",
            "Send an explicit affirmative decision before any metadata leaves the device.",
        )

    receipt = sink.record(
        workspace_id=workspace_id,
        user_id=identity.user_id,
        filename=payload.filename,
        size_bytes=payload.size_bytes,
        duration_ms=payload.duration_ms,
        content_type=payload.content_type,
    )
    return SubmissionResponse(
        submitted=True,
        submission_id=receipt.id,
        inference_state=receipt.inference_state,
        purpose=payload.purpose,
        reason=None,
        request_id=request_id_of(request),
    )
