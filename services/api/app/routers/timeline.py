"""Bounded timeline and segment reads for observed local media.

Both routes re-run the source guard, so a revoked approval, withdrawn consent or
discarded asset blocks the next read. The timeline is ordered by segment index
and paged with a typed cursor; frame and raw-evidence references are returned as
relative references only.
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from .. import accounts, media, observation
from ..auth import Identity
from ..dependencies import active_identity
from ..errors import ApiError, ErrorResponse, request_id_of

router = APIRouter(prefix="/api/v1", tags=["timeline"])


class TimelineSegmentModel(BaseModel):
    segment_id: UUID
    segment_index: int
    track: str
    modality: str
    task: str
    evidence_type: str
    abs_start_ms: int
    abs_end_ms: int
    frame_ref: str | None
    masked_text: str | None


class TrackModel(BaseModel):
    track: str
    modality: str
    segments: int
    availability: str


class MediaModel(BaseModel):
    content_url: str
    content_type: str
    range_supported: bool


class TimelineModel(BaseModel):
    asset_id: UUID
    analysis_id: UUID
    revision: int
    state: str
    duration_ms: int
    track_availability: dict[str, str]
    model_manifest_id: UUID | None
    tracks: list[TrackModel]
    media: MediaModel
    segments: list[TimelineSegmentModel]
    next_cursor: int | None
    request_id: str


class ObservationModel(BaseModel):
    observation_id: UUID
    observation_index: int
    task: str
    evidence_type: str
    text_masked: str | None
    boxes: list[dict[str, Any]]
    raw_ref: str | None
    model_manifest_id: UUID | None


class SegmentModel(BaseModel):
    segment_id: UUID
    analysis_id: UUID
    segment_index: int
    track: str
    modality: str
    task: str
    evidence_type: str
    abs_start_ms: int
    abs_end_ms: int
    frame_ref: str | None
    masked_text: str | None
    model_manifest_id: UUID | None
    observations: list[ObservationModel]
    request_id: str


def _reject(error: Exception) -> ApiError:
    if isinstance(error, accounts.WorkspaceMissing):
        return ApiError(404, "not_found", "Workspace not found.")
    if isinstance(error, accounts.RoleForbidden):
        return ApiError(403, "insufficient_role", "Your role does not allow this read.")
    if isinstance(error, media.MediaError):
        return ApiError(error.status_code, error.code, error.message)
    return ApiError(500, "unexpected", "The request could not be completed.")


@router.get(
    "/workspaces/{workspace_id}/assets/{asset_id}/timeline",
    response_model=TimelineModel,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
    summary="Read the ordered observation timeline and its track availability",
)
async def read_timeline(
    workspace_id: UUID,
    asset_id: UUID,
    request: Request,
    cursor: int | None = Query(default=None, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    identity: Identity = Depends(active_identity),
) -> TimelineModel:
    settings = request.app.state.settings
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            page = await observation.timeline(
                connection,
                settings,
                identity.user_id,
                workspace_id,
                asset_id,
                after=cursor,
                limit=limit,
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return TimelineModel(
        asset_id=page["asset_id"],
        analysis_id=page["analysis_id"],
        revision=page["revision"],
        state=page["state"],
        duration_ms=page["duration_ms"],
        track_availability=page["track_availability"],
        model_manifest_id=page["model_manifest_id"],
        tracks=[TrackModel(**track) for track in page["tracks"]],
        media=MediaModel(**page["media"]),
        segments=[TimelineSegmentModel(**segment) for segment in page["segments"]],
        next_cursor=page["next_cursor"],
        request_id=request_id_of(request),
    )


@router.get(
    "/workspaces/{workspace_id}/assets/{asset_id}/segments/{segment_id}",
    response_model=SegmentModel,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Read one ordered segment with its masked observations",
)
async def read_segment(
    workspace_id: UUID,
    asset_id: UUID,
    segment_id: UUID,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> SegmentModel:
    settings = request.app.state.settings
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            segment = await observation.read_segment(
                connection, settings, identity.user_id, workspace_id, asset_id, segment_id
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return SegmentModel(
        segment_id=segment["segment_id"],
        analysis_id=segment["analysis_id"],
        segment_index=segment["segment_index"],
        track=segment["track"],
        modality=segment["modality"],
        task=segment["task"],
        evidence_type=segment["evidence_type"],
        abs_start_ms=segment["abs_start_ms"],
        abs_end_ms=segment["abs_end_ms"],
        frame_ref=segment["frame_ref"],
        masked_text=segment["masked_text"],
        model_manifest_id=segment["model_manifest_id"],
        observations=[ObservationModel(**item) for item in segment["observations"]],
        request_id=request_id_of(request),
    )
