"""Saved scenarios for the workflow list editor (B17).

A member lists scenarios; a builder creates, previews, edits and deletes them.
Sample values are typed against the compiled draft, so an invalid save answers
422 with the exact field issues, a stale revision answers 412 with the current
revision, and a taken name answers 409. Execution is not offered: the expected
path and effects are computed deterministically and nothing is run.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, Field

from .. import accounts, scenarios
from ..auth import Identity
from ..dependencies import active_identity
from ..errors import ApiError, ErrorResponse, FieldIssue, request_id_of

router = APIRouter(prefix="/api/v1", tags=["scenarios"])


class ScenarioModel(BaseModel):
    scenario_id: UUID
    flow_id: UUID
    workspace_id: UUID
    name: str
    inputs: dict[str, Any]
    expected: dict[str, Any]
    status: str
    revision: int
    computed_revision: int
    draft_revision: int
    created_at: datetime
    updated_at: datetime
    request_id: str


class ScenarioListModel(BaseModel):
    flow_id: UUID
    draft_revision: int
    items: list[ScenarioModel]
    request_id: str


class ScenarioCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    inputs: dict[str, Any] = Field(default_factory=dict)


class ScenarioPatchRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    inputs: dict[str, Any] | None = None


class ScenarioPreviewRequest(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)


class BoundaryCaseModel(BaseModel):
    position: str
    amount_minor: int
    triggers: bool


class ConditionModel(BaseModel):
    node: str
    ref: str
    operator: str
    threshold_minor: int
    cases: list[BoundaryCaseModel]


class ScenarioPreviewModel(BaseModel):
    draft_revision: int
    expected: dict[str, Any]
    condition: ConditionModel | None
    issues: list[FieldIssue]
    request_id: str


class ScenarioDeletedModel(BaseModel):
    scenario_id: UUID
    deleted: bool
    revision: int
    request_id: str


def _parse_if_match(raw: str | None) -> int:
    if raw is None:
        raise ApiError(428, "precondition_required", "Send If-Match with the current scenario revision.")
    value = raw.strip()
    if value.startswith("W/"):
        value = value[2:].strip()
    value = value.strip('"')
    if not value.isdigit() or int(value) < 1:
        raise ApiError(400, "invalid_precondition", "If-Match must be the scenario revision.")
    return int(value)


def _reject(error: Exception) -> ApiError:
    if isinstance(error, accounts.WorkspaceMissing):
        return ApiError(404, "not_found", "Workspace not found.")
    if isinstance(error, accounts.RoleForbidden):
        return ApiError(403, "insufficient_role", "Only a builder or above may change scenarios.")
    if isinstance(error, scenarios.ScenarioMissing):
        return ApiError(404, "not_found", "That scenario is not available here.")
    if isinstance(error, scenarios.ScenarioConflict):
        return ApiError(
            412,
            "precondition_failed",
            "The scenario changed; read it again.",
            headers={"ETag": f'"{error.current_revision}"'},
        )
    if isinstance(error, scenarios.ScenarioNameTaken):
        return ApiError(409, "scenario_name_taken", "This flow already has a scenario with that name.")
    if isinstance(error, scenarios.ScenarioInvalid):
        return ApiError(
            422,
            "invalid_scenario",
            "The scenario could not be saved.",
            field_issues=[
                FieldIssue(field=item.get("path", "inputs"), code=item.get("code", "invalid"), message=item.get("message", "Invalid value."))
                for item in error.issues[:29]
            ],
        )
    return ApiError(500, "unexpected", "The request could not be completed.")


def _model(view: scenarios.ScenarioView, workspace_id: UUID, draft_revision: int, request: Request) -> ScenarioModel:
    return ScenarioModel(
        scenario_id=view.id,
        flow_id=view.flow_id,
        workspace_id=workspace_id,
        name=view.name,
        inputs=view.inputs,
        expected=view.expected,
        status=view.status,
        revision=view.revision,
        computed_revision=view.computed_revision,
        draft_revision=draft_revision,
        created_at=view.created_at,
        updated_at=view.updated_at,
        request_id=request_id_of(request),
    )


@router.get(
    "/workspaces/{workspace_id}/flows/{flow_id}/scenarios",
    response_model=ScenarioListModel,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="List saved scenarios with their expected effects",
)
async def list_scenarios(
    workspace_id: UUID,
    flow_id: UUID,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> ScenarioListModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            revision, views = await scenarios.list_scenarios(connection, identity.user_id, workspace_id, flow_id)
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return ScenarioListModel(
        flow_id=flow_id,
        draft_revision=revision,
        items=[_model(view, workspace_id, revision, request) for view in views],
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces/{workspace_id}/flows/{flow_id}/scenarios/preview",
    response_model=ScenarioPreviewModel,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
    summary="Compute the expected effects of unsaved sample values",
)
async def preview_scenario(
    workspace_id: UUID,
    flow_id: UUID,
    payload: ScenarioPreviewRequest,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> ScenarioPreviewModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            preview = await scenarios.preview_scenario(
                connection, identity.user_id, workspace_id, flow_id, inputs=payload.inputs
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return ScenarioPreviewModel(
        draft_revision=preview.draft_revision,
        expected=preview.expected,
        condition=None
        if preview.condition is None
        else ConditionModel(
            node=preview.condition["node"],
            ref=preview.condition["ref"],
            operator=preview.condition["operator"],
            threshold_minor=preview.condition["threshold_minor"],
            cases=[BoundaryCaseModel(**row) for row in preview.condition["cases"]],
        ),
        issues=[
            FieldIssue(
                field=item.get("path", "inputs"),
                code=item.get("code", "invalid"),
                message=item.get("message", "Invalid value."),
            )
            for item in preview.issues[:29]
        ],
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces/{workspace_id}/flows/{flow_id}/scenarios",
    response_model=ScenarioModel,
    status_code=201,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Save a scenario with typed sample values",
)
async def create_scenario(
    workspace_id: UUID,
    flow_id: UUID,
    payload: ScenarioCreateRequest,
    request: Request,
    response: Response,
    identity: Identity = Depends(active_identity),
) -> ScenarioModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            view = await scenarios.create_scenario(
                connection,
                identity.user_id,
                workspace_id,
                flow_id,
                name=payload.name,
                inputs=payload.inputs,
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    response.headers["ETag"] = f'"{view.revision}"'
    return _model(view, workspace_id, view.computed_revision, request)


@router.patch(
    "/workspaces/{workspace_id}/scenarios/{scenario_id}",
    response_model=ScenarioModel,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        412: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        428: {"model": ErrorResponse},
    },
    summary="Edit a scenario under If-Match",
)
async def patch_scenario(
    workspace_id: UUID,
    scenario_id: UUID,
    payload: ScenarioPatchRequest,
    request: Request,
    response: Response,
    if_match: str | None = Header(default=None, alias="If-Match"),
    identity: Identity = Depends(active_identity),
) -> ScenarioModel:
    expected = _parse_if_match(if_match)
    if payload.name is None and payload.inputs is None:
        raise ApiError(422, "nothing_to_change", "Send a name or sample values to change.")
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            view = await scenarios.update_scenario(
                connection,
                identity.user_id,
                workspace_id,
                scenario_id,
                expected_revision=expected,
                name=payload.name,
                inputs=payload.inputs,
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    response.headers["ETag"] = f'"{view.revision}"'
    return _model(view, workspace_id, view.computed_revision, request)


@router.delete(
    "/workspaces/{workspace_id}/scenarios/{scenario_id}",
    response_model=ScenarioDeletedModel,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        412: {"model": ErrorResponse},
        428: {"model": ErrorResponse},
    },
    summary="Delete a scenario under If-Match",
)
async def delete_scenario(
    workspace_id: UUID,
    scenario_id: UUID,
    request: Request,
    if_match: str | None = Header(default=None, alias="If-Match"),
    identity: Identity = Depends(active_identity),
) -> ScenarioDeletedModel:
    expected = _parse_if_match(if_match)
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            revision = await scenarios.delete_scenario(
                connection, identity.user_id, workspace_id, scenario_id, expected_revision=expected
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return ScenarioDeletedModel(
        scenario_id=scenario_id,
        deleted=True,
        revision=revision,
        request_id=request_id_of(request),
    )
