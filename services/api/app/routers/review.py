"""Evidence review: one protected exact read and the answers command (B16).

The read returns ordered, permission-checked observations, the citations of any
comparison question with their liveness, coverage gaps with exact times and the
approval blockers. It materialises derived questions idempotently. The command
records one authenticated answer with provenance, invalidates dependent draft
proposals and returns regenerated boundary tests. A viewer reads but cannot
answer; a foreign workspace stays a neutral 404.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .. import accounts, media, review
from ..auth import Identity
from ..dependencies import active_identity
from ..errors import ApiError, ErrorResponse, request_id_of

router = APIRouter(prefix="/api/v1", tags=["review"])


class CitationModel(BaseModel):
    segment_id: UUID
    abs_start_ms: int
    abs_end_ms: int
    track: str
    modality: str
    provenance: str
    text: str
    operator: str
    status: str


class CandidateModel(BaseModel):
    key: str
    label: str


class BoundaryRowModel(BaseModel):
    position: str
    amount_minor: int
    amount_display: str
    currency: str
    triggers: bool


class AnswerModel(BaseModel):
    answer_id: UUID
    revision: int
    selected: str
    currency: str | None
    evidence_ids: list[str]
    author_user_id: UUID
    created_at: datetime


class QuestionModel(BaseModel):
    question_id: UUID
    field_path: str
    reason: str
    prompt: str
    state: str
    revision: int
    candidates: list[CandidateModel]
    citations: list[CitationModel]
    answer: AnswerModel | None
    operator: str | None
    boundary_tests: list[BoundaryRowModel]
    amount_minor: int
    currency: str


class ObservationModel(BaseModel):
    track: str
    modality: str
    provenance: str
    abs_start_ms: int
    abs_end_ms: int
    text: str
    segment_ids: list[UUID]
    merged_count: int
    available: bool


class ConflictModel(BaseModel):
    amount_minor: int
    operators: list[str]
    citations: list[UUID]


class GapModel(BaseModel):
    window_index: int | None
    start_ms: int
    end_ms: int
    reason: str


class RangeModel(BaseModel):
    start_ms: int
    end_ms: int


class ReviewModel(BaseModel):
    analysis_id: UUID
    workspace_id: UUID
    asset_id: UUID
    asset_generation: int
    state: str
    revision: int
    duration_ms: int
    consent_revision: int
    source_available: bool
    questions: list[QuestionModel]
    observations: list[ObservationModel]
    conflicts: list[ConflictModel]
    gaps: list[GapModel]
    expected_ranges: list[RangeModel]
    observed_ranges: list[RangeModel]
    approval_blocked: bool
    blockers: list[str]
    request_id: str


class AnswerRequest(BaseModel):
    question_id: UUID
    question_revision: int = Field(ge=1, le=100000)
    choice: Literal["gt", "gte", "check"]
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)
    feedback: str | None = Field(default=None, max_length=1000)


class AnswerResultModel(BaseModel):
    answer_id: UUID
    revision: int
    question_id: UUID
    question_revision: int
    state: str
    operator: str | None
    threshold_minor: int | None
    currency: str | None
    boundary_tests: list[BoundaryRowModel]
    invalidated_proposals: int
    evidence_ids: list[str]
    request_id: str


def _reject(error: Exception) -> ApiError:
    if isinstance(error, accounts.WorkspaceMissing):
        return ApiError(404, "not_found", "Workspace not found.")
    if isinstance(error, accounts.RoleForbidden):
        return ApiError(403, "insufficient_role", "Your role does not allow this change.")
    if isinstance(error, media.MediaError):
        return ApiError(error.status_code, error.code, error.message)
    return ApiError(500, "unexpected", "The request could not be completed.")


def _question_model(question: dict[str, Any]) -> QuestionModel:
    answer = question.get("answer")
    return QuestionModel(
        question_id=question["id"],
        field_path=question["field_path"],
        reason=question["reason"],
        prompt=question["prompt"],
        state=question["state"],
        revision=question["revision"],
        candidates=[CandidateModel(**item) for item in question["candidates"]],
        citations=[CitationModel(**item) for item in question["citations"]],
        answer=None
        if answer is None
        else AnswerModel(
            answer_id=answer["answer_id"],
            revision=answer["revision"],
            selected=answer["selected"],
            currency=answer["currency"],
            evidence_ids=answer["evidence_ids"],
            author_user_id=answer["author_user_id"],
            created_at=answer["created_at"],
        ),
        operator=question.get("resolved_operator"),
        boundary_tests=[BoundaryRowModel(**row) for row in question["boundary_tests"]],
        amount_minor=question["amount_minor"],
        currency=question["currency"],
    )


@router.get(
    "/workspaces/{workspace_id}/analyses/{analysis_id}/review",
    response_model=ReviewModel,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Read ordered evidence, the comparison question, gaps and blockers",
)
async def read_review(
    workspace_id: UUID,
    analysis_id: UUID,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> ReviewModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            state = await review.review_state(connection, identity.user_id, workspace_id, analysis_id)
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return ReviewModel(
        analysis_id=state.analysis_id,
        workspace_id=state.workspace_id,
        asset_id=state.asset_id,
        asset_generation=state.asset_generation,
        state=state.state,
        revision=state.revision,
        duration_ms=state.duration_ms,
        consent_revision=state.consent_revision,
        source_available=state.source_available,
        questions=[_question_model(question) for question in state.questions],
        observations=[
            ObservationModel(
                track=item["track"],
                modality=item["modality"],
                provenance=item["provenance"],
                abs_start_ms=item["abs_start_ms"],
                abs_end_ms=item["abs_end_ms"],
                text=item["text"],
                segment_ids=item["segment_ids"],
                merged_count=item["merged_count"],
                available=item["available"],
            )
            for item in state.observations
        ],
        conflicts=[
            ConflictModel(amount_minor=item["amount_minor"], operators=item["operators"], citations=item["citations"])
            for item in state.conflicts
        ],
        gaps=[GapModel(**item) for item in state.gaps],
        expected_ranges=[RangeModel(**item) for item in state.expected_ranges],
        observed_ranges=[RangeModel(**item) for item in state.observed_ranges],
        approval_blocked=state.approval_blocked,
        blockers=state.blockers,
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces/{workspace_id}/analyses/{analysis_id}/answers",
    response_model=AnswerResultModel,
    status_code=201,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Record an authenticated answer and regenerate the boundary tests",
)
async def answer_question(
    workspace_id: UUID,
    analysis_id: UUID,
    payload: AnswerRequest,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> AnswerResultModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            result = await review.record_answer(
                connection,
                identity.user_id,
                workspace_id,
                analysis_id,
                question_id=payload.question_id,
                question_revision=payload.question_revision,
                choice=payload.choice,
                evidence_ids=payload.evidence_ids,
                feedback=payload.feedback,
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return AnswerResultModel(
        answer_id=result["answer_id"],
        revision=result["revision"],
        question_id=result["question_id"],
        question_revision=result["question_revision"],
        state=result["state"],
        operator=result["operator"],
        threshold_minor=result["threshold_minor"],
        currency=result["currency"],
        boundary_tests=[BoundaryRowModel(**row) for row in result["boundary_tests"]],
        invalidated_proposals=result["invalidated_proposals"],
        evidence_ids=result["evidence_ids"],
        request_id=request_id_of(request),
    )
