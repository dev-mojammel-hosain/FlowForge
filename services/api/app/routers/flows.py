"""Flows, versioned drafts and the resettable sample under /api/v1.

Reads are member-scoped; writes need builder or above and a matching `If-Match`
revision. A draft is provisional data only: the response always reports
`executable: false`, and no route starts work. A stale save changes nothing and
answers 412 with the current revision.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator

from .. import accounts, flows
from ..auth import Identity
from ..dependencies import active_identity
from ..errors import ApiError, ErrorResponse, request_id_of

router = APIRouter(prefix="/api/v1", tags=["flows"])

MAX_TAGS = 12
MAX_TAG_LENGTH = 32
MAX_NODES = 200
MAX_EDGES = 400


class FlowResponse(BaseModel):
    id: UUID
    name: str
    tags: list[str]
    lifecycle: str
    source_kind: str
    sample: bool
    version: int
    draft_revision: int
    draft_status: str
    updated_at: datetime
    request_id: str


class FlowListResponse(BaseModel):
    items: list[FlowResponse]
    request_id: str


class FlowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)

    @field_validator("name")
    @classmethod
    def _name_present(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Enter a workflow name.")
        return cleaned

    @field_validator("tags")
    @classmethod
    def _tags_clean(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for tag in value:
            trimmed = tag.strip()
            if not trimmed:
                continue
            if len(trimmed) > MAX_TAG_LENGTH:
                raise ValueError(f"Tags are limited to {MAX_TAG_LENGTH} characters.")
            if trimmed not in cleaned:
                cleaned.append(trimmed)
        return cleaned


class FlowPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    tags: list[str] | None = Field(default=None, max_length=MAX_TAGS)

    @field_validator("name")
    @classmethod
    def _name_present(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Enter a workflow name.")
        return cleaned

    @field_validator("tags")
    @classmethod
    def _tags_clean(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return FlowCreate._tags_clean(value)

    @model_validator(mode="after")
    def _at_least_one(self) -> "FlowPatch":
        if self.name is None and self.tags is None:
            raise ValueError("Send at least one of name or tags.")
        return self


class DraftResponse(BaseModel):
    flow_id: UUID
    revision: int
    graph: dict[str, Any]
    layout: dict[str, Any]
    validation: list[Any]
    status: str
    executable: bool
    updated_at: datetime
    request_id: str


class DraftPatch(BaseModel):
    graph: dict[str, Any]
    layout: dict[str, Any] = Field(default_factory=lambda: {"positions": {}})

    @field_validator("graph")
    @classmethod
    def _graph_shape(cls, value: dict[str, Any]) -> dict[str, Any]:
        nodes = value.get("nodes", [])
        edges = value.get("edges", [])
        if not isinstance(nodes, list) or not isinstance(edges, list):
            raise ValueError("A draft graph needs node and edge lists.")
        if len(nodes) > MAX_NODES or len(edges) > MAX_EDGES:
            raise ValueError("This draft is larger than one save may hold.")
        for node in nodes:
            if not isinstance(node, dict) or not isinstance(node.get("id"), str):
                raise ValueError("Every node needs a string id.")
        for edge in edges:
            if (
                not isinstance(edge, dict)
                or not isinstance(edge.get("from"), str)
                or not isinstance(edge.get("to"), str)
            ):
                raise ValueError("Every edge needs from and to ids.")
        return value

    @field_validator("layout")
    @classmethod
    def _layout_shape(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(value.get("positions", {}), dict):
            raise ValueError("Draft layout positions must be an object.")
        return value


class SampleReset(BaseModel):
    sample_id: str = Field(min_length=1, max_length=64)


def _flow_response(view: flows.FlowView, request: Request, response: Response | None = None) -> FlowResponse:
    if response is not None:
        response.headers["ETag"] = f'"{view.version}"'
    return FlowResponse(
        id=view.id,
        name=view.name,
        tags=list(view.tags),
        lifecycle=view.lifecycle,
        source_kind=view.source_kind,
        sample=view.sample,
        version=view.version,
        draft_revision=view.draft_revision,
        draft_status=view.draft_status,
        updated_at=view.updated_at,
        request_id=request_id_of(request),
    )


def _draft_response(view: flows.DraftView, request: Request, response: Response) -> DraftResponse:
    response.headers["ETag"] = f'"{view.revision}"'
    return DraftResponse(
        flow_id=view.flow_id,
        revision=view.revision,
        graph=view.graph,
        layout=view.layout,
        validation=view.validation,
        status=view.status,
        executable=view.executable,
        updated_at=view.updated_at,
        request_id=request_id_of(request),
    )


def _parse_if_match(raw: str | None, what: str) -> int:
    if raw is None:
        raise ApiError(428, "precondition_required", f"Send If-Match with the current {what} revision.")
    value = raw.strip()
    if value.startswith("W/"):
        value = value[2:].strip()
    value = value.strip('"')
    if not value.isdigit() or int(value) < 1:
        raise ApiError(400, "invalid_precondition", f"If-Match must be the {what} revision.")
    return int(value)


def _conflict(code: str, current: int, message: str) -> ApiError:
    return ApiError(412, code, message, headers={"ETag": f'"{current}"'})


@router.get(
    "/workspaces/{workspace_id}/flows",
    response_model=FlowListResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="List flows in this workspace, optionally by name",
)
async def list_flows(
    workspace_id: UUID,
    request: Request,
    search: str | None = Query(default=None, max_length=120),
    identity: Identity = Depends(active_identity),
) -> FlowListResponse:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            rows = await flows.list_flows(connection, identity.user_id, workspace_id, search=search)
    except accounts.WorkspaceMissing as exc:
        raise ApiError(404, "not_found", "Workspace not found.") from exc
    return FlowListResponse(
        items=[_flow_response(row, request) for row in rows],
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces/{workspace_id}/flows",
    response_model=FlowResponse,
    status_code=201,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
    summary="Create a flow with a pending draft",
)
async def create_flow(
    workspace_id: UUID,
    payload: FlowCreate,
    request: Request,
    response: Response,
    identity: Identity = Depends(active_identity),
) -> FlowResponse:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            view = await flows.create_flow(
                connection,
                identity.user_id,
                workspace_id,
                name=payload.name,
                tags=tuple(payload.tags),
            )
    except accounts.WorkspaceMissing as exc:
        raise ApiError(404, "not_found", "Workspace not found.") from exc
    except accounts.RoleForbidden as exc:
        raise ApiError(403, "insufficient_role", "Only a builder or above may create a flow.") from exc
    return _flow_response(view, request, response)


@router.get(
    "/workspaces/{workspace_id}/flows/{flow_id}",
    response_model=FlowResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Read one flow as a member",
)
async def read_flow(
    workspace_id: UUID,
    flow_id: UUID,
    request: Request,
    response: Response,
    identity: Identity = Depends(active_identity),
) -> FlowResponse:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            view = await flows.get_flow(connection, identity.user_id, workspace_id, flow_id)
    except (accounts.WorkspaceMissing, flows.FlowMissing) as exc:
        raise ApiError(404, "not_found", "Workflow not found.") from exc
    return _flow_response(view, request, response)




@router.patch(
    "/workspaces/{workspace_id}/flows/{flow_id}",
    response_model=FlowResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        412: {"model": ErrorResponse},
        428: {"model": ErrorResponse},
    },
    summary="Rename a flow under If-Match",
)
async def rename_flow(
    workspace_id: UUID,
    flow_id: UUID,
    payload: FlowPatch,
    request: Request,
    response: Response,
    if_match: str | None = Header(default=None, alias="If-Match"),
    identity: Identity = Depends(active_identity),
) -> FlowResponse:
    expected = _parse_if_match(if_match, "flow")
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            view = await flows.rename_flow(
                connection,
                identity.user_id,
                workspace_id,
                flow_id,
                name=payload.name,
                tags=None if payload.tags is None else tuple(payload.tags),
                expected_version=expected,
            )
    except (accounts.WorkspaceMissing, flows.FlowMissing) as exc:
        raise ApiError(404, "not_found", "Workflow not found.") from exc
    except accounts.RoleForbidden as exc:
        raise ApiError(403, "insufficient_role", "Only a builder or above may rename a flow.") from exc
    except flows.FlowConflict as exc:
        raise _conflict(
            "precondition_failed", exc.current_version, "The workflow changed; read it again."
        ) from exc
    return _flow_response(view, request, response)


@router.get(
    "/workspaces/{workspace_id}/flows/{flow_id}/draft",
    response_model=DraftResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Read the current draft revision",
)
async def read_draft(
    workspace_id: UUID,
    flow_id: UUID,
    request: Request,
    response: Response,
    identity: Identity = Depends(active_identity),
) -> DraftResponse:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            view = await flows.get_draft(connection, identity.user_id, workspace_id, flow_id)
    except (accounts.WorkspaceMissing, flows.DraftMissing) as exc:
        raise ApiError(404, "not_found", "Draft not found.") from exc
    return _draft_response(view, request, response)


@router.patch(
    "/workspaces/{workspace_id}/flows/{flow_id}/draft",
    response_model=DraftResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        412: {"model": ErrorResponse},
        428: {"model": ErrorResponse},
    },
    summary="Save a provisional draft under If-Match",
)
async def save_draft(
    workspace_id: UUID,
    flow_id: UUID,
    payload: DraftPatch,
    request: Request,
    response: Response,
    if_match: str | None = Header(default=None, alias="If-Match"),
    identity: Identity = Depends(active_identity),
) -> DraftResponse:
    expected = _parse_if_match(if_match, "draft")
    try:
        async with request.app.state.db.request(


            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            view = await flows.save_draft(
                connection,
                identity.user_id,
                workspace_id,
                flow_id,
                graph=payload.graph,
                layout=payload.layout,
                expected_revision=expected,
            )
    except (accounts.WorkspaceMissing, flows.DraftMissing) as exc:
        raise ApiError(404, "not_found", "Draft not found.") from exc
    except accounts.RoleForbidden as exc:
        raise ApiError(403, "insufficient_role", "Only a builder or above may save a draft.") from exc
    except flows.DraftConflict as exc:
        raise _conflict(
            "precondition_failed", exc.current_revision, "The draft changed; read it again."
        ) from exc
    return _draft_response(view, request, response)


@router.post(
    "/workspaces/{workspace_id}/sample/reset",
    response_model=FlowResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
    summary="Restore the synthetic sample in this workspace",
)
async def reset_sample(
    workspace_id: UUID,
    payload: SampleReset,
    request: Request,
    response: Response,
    identity: Identity = Depends(active_identity),
) -> FlowResponse:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            view = await flows.reset_sample(
                connection, identity.user_id, workspace_id, sample_key=payload.sample_id
            )
    except (accounts.WorkspaceMissing, flows.FlowMissing) as exc:
        raise ApiError(404, "not_found", "Sample not found.") from exc
    except accounts.RoleForbidden as exc:
        raise ApiError(403, "insufficient_role", "Only a builder or above may reset the sample.") from exc
    return _flow_response(view, request, response)


class ValidateRequest(BaseModel):
    draft_revision: int = Field(ge=1)
    scenario_ids: list[str] = Field(default_factory=list, max_length=10)
    approve: bool = False


class ValidateResponse(BaseModel):
    status: str
    app: str | None
    executable: bool
    issues: list[dict[str, Any]]
    workflow_identity: str | None
    decision_identity: str | None
    draft_revision: int
    projection_id: UUID | None
    request_id: str


@router.post(
    "/workspaces/{workspace_id}/flows/{flow_id}/validate",
    response_model=ValidateResponse,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        412: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Compile a draft revision into the typed IR and report identities",
)
async def validate_flow(
    workspace_id: UUID,
    flow_id: UUID,
    payload: ValidateRequest,
    request: Request,
    response: Response,
    identity: Identity = Depends(active_identity),
) -> ValidateResponse:
    if payload.scenario_ids:
        raise ApiError(
            422,
            "scenario_run_unavailable",
            "Scenario runs are scheduled in a later batch; send no scenario ids to compile.",
        )
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            result, projection = await flows.validate_draft(
                connection,
                identity.user_id,
                workspace_id,
                flow_id,
                draft_revision=payload.draft_revision,
                approve=payload.approve,
            )
    except (accounts.WorkspaceMissing, flows.DraftMissing) as exc:
        raise ApiError(404, "not_found", "Draft not found.") from exc
    except accounts.RoleForbidden as exc:
        raise ApiError(403, "insufficient_role", "Only a builder or above may validate a draft.") from exc
    except flows.DraftConflict as exc:
        raise _conflict("precondition_failed", exc.current_revision, "The draft changed; read it again.") from exc
    except flows.ProjectionConflict as exc:
        raise ApiError(409, "projection_immutable", "That draft revision is already approved with another identity.") from exc
    response.headers["ETag"] = f'"draft-{payload.draft_revision}"'
    return ValidateResponse(
        status="valid" if result.executable else "invalid",
        app=result.app or None,
        executable=result.executable,
        issues=result.issues,
        workflow_identity=result.workflow_identity or None,
        decision_identity=result.decision_identity or None,
        draft_revision=payload.draft_revision,
        projection_id=projection.id if projection is not None else None,
        request_id=request_id_of(request),
    )

