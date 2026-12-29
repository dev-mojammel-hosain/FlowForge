"""Durable analysis jobs under /api/v1.

Creating a job needs a verified source, an active analysis consent and a measured
duration. The job id is deterministic, so a repeated request resumes the same
row. Reads are member-scoped; only a builder may create or retry a window.
Coverage is paged and names the exact expected, observed and missing ranges.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, Field

from .. import accounts, analysis, media
from ..auth import Identity
from ..dependencies import active_identity
from ..errors import ApiError, ErrorResponse, request_id_of

logger = logging.getLogger("flowforge.api")
router = APIRouter(prefix="/api/v1", tags=["analyses"])


class AnalysisRequest(BaseModel):
    asset_id: UUID
    revision: int = Field(default=1, ge=1, le=1000)
    stage: Literal["observation"] = "observation"
    questions: list[str] = Field(default_factory=list, max_length=10)


class SegmentModel(BaseModel):
    window_id: UUID
    window_index: int
    core_start_ms: int
    core_end_ms: int
    context_start_ms: int
    context_end_ms: int
    input_digest: str


class AnalysisModel(BaseModel):
    analysis_id: UUID
    asset_id: UUID
    asset_generation: int
    revision: int
    stage: str
    state: str
    error_code: str | None
    duration_ms: int
    consent_revision: int
    questions: list[str]
    progress: dict[str, Any]
    result_links: dict[str, Any]
    segments: list[SegmentModel]
    coverage_url: str
    events_url: str
    created: bool
    request_id: str


class CheckpointModel(BaseModel):
    stage: str
    status: str
    recorded_at: datetime


class WindowCoverageModel(BaseModel):
    window_id: UUID
    window_index: int
    core_start_ms: int
    core_end_ms: int
    context_start_ms: int
    context_end_ms: int
    status: str
    attempt: int
    heartbeat_at: datetime | None
    error_code: str | None
    result_ref: str | None
    coverage_observed_ms: int
    checkpoint: CheckpointModel | None
    retry_path: str | None


class CoverageModel(BaseModel):
    analysis_id: UUID
    state: str
    progress: dict[str, Any]
    windows: list[WindowCoverageModel]
    expected_ranges: list[dict[str, int]]
    observed_ranges: list[dict[str, int]]
    gaps: list[dict[str, Any]]
    failures: list[dict[str, Any]]
    next_cursor: int | None
    request_id: str


class RetryModel(BaseModel):
    analysis_id: UUID
    window_id: UUID
    job_id: UUID
    attempt: int
    state: str
    status_url: str
    request_id: str


def _reject(error: Exception) -> ApiError:
    if isinstance(error, accounts.WorkspaceMissing):
        return ApiError(404, "not_found", "Workspace not found.")
    if isinstance(error, accounts.RoleForbidden):
        return ApiError(403, "insufficient_role", "Your role does not allow this change.")
    if isinstance(error, analysis.AnalysisCapacityError):
        # A stable, retryable refusal with guidance and the caller's own queue
        # state only; no other workspace's activity is ever included.
        return ApiError(
            429,
            error.code,
            error.message,
            headers={"Retry-After": str(error.retry_after_seconds)},
        )
    if isinstance(error, media.MediaError):
        return ApiError(error.status_code, error.code, error.message)
    # An unexpected failure is logged with its traceback and still answers with
    # the normalized envelope, never internal text.
    logger.exception(
        "analysis_route_failed",
        extra={"event": "analysis_route_failed", "code": type(error).__name__},
    )
    return ApiError(500, "unexpected", "The request could not be completed.")


def _segments(view: analysis.AnalysisView) -> list[SegmentModel]:
    return [
        SegmentModel(
            window_id=plan.window_id,
            window_index=plan.window_index,
            core_start_ms=plan.core_start_ms,
            core_end_ms=plan.core_end_ms,
            context_start_ms=plan.context_start_ms,
            context_end_ms=plan.context_end_ms,
            input_digest=plan.input_digest,
        )
        for plan in view.windows
    ]


def _analysis_model(view: analysis.AnalysisView, request: Request) -> AnalysisModel:
    workspace_id = request.path_params["workspace_id"]
    return AnalysisModel(
        analysis_id=view.analysis_id,
        asset_id=view.asset_id,
        asset_generation=view.asset_generation,
        revision=view.revision,
        stage=view.stage,
        state=view.state,
        error_code=view.error_code,
        duration_ms=view.duration_ms,
        consent_revision=view.consent_revision,
        questions=view.questions,
        progress=view.progress,
        result_links=view.result_links,
        segments=_segments(view),
        coverage_url=f"/api/v1/workspaces/{workspace_id}/analyses/{view.analysis_id}/coverage",
        events_url=f"/api/workspaces/{workspace_id}/analyses/{view.analysis_id}/events",
        created=view.created,
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces/{workspace_id}/analyses",
    response_model=AnalysisModel,
    status_code=201,
    responses={
        200: {"description": "An identical replay returned the existing job"},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        428: {"model": ErrorResponse},
        429: {"model": ErrorResponse, "description": "Bounded admission is full; nothing was queued"},
    },
    summary="Start a durable local analysis job for a consented source",
)
async def create_analysis(
    workspace_id: UUID,
    payload: AnalysisRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: Identity = Depends(active_identity),
) -> AnalysisModel:
    digest = analysis.command_digest(
        "analysis-create",
        workspace_id,
        payload.asset_id,
        payload.revision,
        payload.stage,
        "|".join(payload.questions),
    )
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            replay = await analysis.begin_idempotent(
                connection,
                identity.user_id,
                workspace_id,
                scope="analysis-create",
                key=idempotency_key or "",
                digest=digest,
            )
            if replay is not None:
                existing = uuid.UUID(str(replay.get("analysis_id")))
                view = await analysis.read_analysis(connection, identity.user_id, workspace_id, existing)
                response.status_code = 200
            else:
                view = await analysis.create_analysis(
                    connection,
                    identity.user_id,
                    workspace_id,
                    asset_id=payload.asset_id,
                    revision=payload.revision,
                    stage=payload.stage,
                    questions=payload.questions,
                    settings=request.app.state.settings,
                )
                await analysis.complete_idempotent(
                    connection,
                    identity.user_id,
                    workspace_id,
                    scope="analysis-create",
                    key=idempotency_key or "",
                    digest=digest,
                    resource_kind="analysis",
                    resource_id=view.analysis_id,
                    result={"analysis_id": str(view.analysis_id)},
                )
    except Exception as error:  # noqa: BLE001 - mapped to a typed response
        raise _reject(error) from error
    return _analysis_model(view, request)


@router.get(
    "/workspaces/{workspace_id}/analyses/{analysis_id}",
    response_model=AnalysisModel,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Read one analysis job, its stage, segments and questions",
)
async def read_analysis(
    workspace_id: UUID,
    analysis_id: UUID,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> AnalysisModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            view = await analysis.read_analysis(connection, identity.user_id, workspace_id, analysis_id)
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return _analysis_model(view, request)


@router.get(
    "/workspaces/{workspace_id}/analyses/{analysis_id}/coverage",
    response_model=CoverageModel,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Paged coverage: expected, observed, gaps, failures and checkpoints",
)
async def read_coverage(
    workspace_id: UUID,
    analysis_id: UUID,
    request: Request,
    cursor: int | None = Query(default=None, ge=0),
    limit: int = Query(default=analysis.DEFAULT_PAGE, ge=1, le=analysis.MAX_PAGE),
    identity: Identity = Depends(active_identity),
) -> CoverageModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            page = await analysis.coverage(
                connection, identity.user_id, workspace_id, analysis_id, after=cursor, limit=limit
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return CoverageModel(
        analysis_id=page.analysis_id,
        state=page.state,
        progress=page.progress,
        windows=[
            WindowCoverageModel(
                window_id=row["window_id"],
                window_index=row["window_index"],
                core_start_ms=row["core_start_ms"],
                core_end_ms=row["core_end_ms"],
                context_start_ms=row["context_start_ms"],
                context_end_ms=row["context_end_ms"],
                status=row["status"],
                attempt=row["attempt"],
                heartbeat_at=row["heartbeat_at"],
                error_code=row["error_code"],
                result_ref=row["result_ref"],
                coverage_observed_ms=row["coverage_observed_ms"],
                checkpoint=None
                if row["checkpoint"] is None
                else CheckpointModel(**row["checkpoint"]),
                retry_path=row["retry_path"],
            )
            for row in page.windows
        ],
        expected_ranges=page.expected_ranges,
        observed_ranges=page.observed_ranges,
        gaps=page.gaps,
        failures=page.failures,
        next_cursor=page.next_cursor,
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces/{workspace_id}/analyses/{analysis_id}/windows/{window_id}/retry",
    response_model=RetryModel,
    status_code=202,
    responses={
        200: {"description": "An identical replay returned the original retry"},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        428: {"model": ErrorResponse},
        429: {"model": ErrorResponse, "description": "Bounded admission is full; nothing was queued"},
    },
    summary="Queue one scoped retry for a failed or unavailable window",
)
async def retry_window(
    workspace_id: UUID,
    analysis_id: UUID,
    window_id: UUID,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: Identity = Depends(active_identity),
) -> RetryModel:
    digest = analysis.command_digest("analysis-retry", workspace_id, analysis_id, window_id)
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            replay = await analysis.begin_idempotent(
                connection,
                identity.user_id,
                workspace_id,
                scope="analysis-retry",
                key=idempotency_key or "",
                digest=digest,
            )
            if replay is not None:
                result = analysis.RetryResult(
                    analysis_id=uuid.UUID(str(replay.get("analysis_id"))),
                    window_id=uuid.UUID(str(replay.get("window_id"))),
                    job_id=uuid.UUID(str(replay.get("job_id"))),
                    attempt=int(replay.get("attempt", 1)),
                    state=str(replay.get("state", "queued")),
                )
                response.status_code = 200
            else:
                result = await analysis.retry_window(
                    connection,
                    identity.user_id,
                    workspace_id,
                    analysis_id,
                    window_id,
                    settings=request.app.state.settings,
                )
                await analysis.complete_idempotent(
                    connection,
                    identity.user_id,
                    workspace_id,
                    scope="analysis-retry",
                    key=idempotency_key or "",
                    digest=digest,
                    resource_kind="analysis_window",
                    resource_id=result.window_id,
                    result={
                        "analysis_id": str(result.analysis_id),
                        "window_id": str(result.window_id),
                        "job_id": str(result.job_id),
                        "attempt": result.attempt,
                        "state": result.state,
                    },
                )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return RetryModel(
        analysis_id=result.analysis_id,
        window_id=result.window_id,
        job_id=result.job_id,
        attempt=result.attempt,
        state=result.state,
        status_url=f"/api/v1/workspaces/{workspace_id}/analyses/{result.analysis_id}/coverage",
        request_id=request_id_of(request),
    )
