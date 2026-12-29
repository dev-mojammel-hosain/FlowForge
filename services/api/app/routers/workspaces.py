"""Account context and workspace commands under /api/v1.

GET /me is the signed-in user's own account context. Workspaces are read by any
active member, edited by owner/admin under If-Match, and a foreign or missing
workspace always answers the same neutral 404.
"""
from __future__ import annotations

from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator

from .. import accounts
from ..accounts import MembershipView, WorkspaceView
from ..auth import Identity
from ..dependencies import active_identity
from ..errors import ApiError, ErrorResponse, request_id_of

router = APIRouter(prefix="/api/v1", tags=["account"])


def _timezone_is_iana(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Choose an IANA time zone.")
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Choose an IANA time zone, such as Europe/Berlin.") from exc
    return cleaned


class MembershipModel(BaseModel):
    workspace_id: UUID
    name: str
    timezone: str
    kind: str
    role: str
    status: str
    version: int


class MeResponse(BaseModel):
    user_id: UUID
    memberships: list[MembershipModel]
    request_id: str


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    timezone: str = Field(min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def _name_is_present(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Enter a workspace name.")
        return cleaned

    @field_validator("timezone")
    @classmethod
    def _timezone_is_iana(cls, value: str) -> str:
        return _timezone_is_iana(value)


class WorkspacePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def _name_is_present(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Enter a workspace name.")
        return cleaned

    @field_validator("timezone")
    @classmethod
    def _timezone_is_iana(cls, value: str | None) -> str | None:
        return None if value is None else _timezone_is_iana(value)

    @model_validator(mode="after")
    def _at_least_one_field(self) -> "WorkspacePatch":
        if self.name is None and self.timezone is None:
            raise ValueError("Send at least one of name or timezone.")
        return self


class WorkspaceResponse(BaseModel):
    id: UUID
    name: str
    timezone: str
    kind: str
    status: str
    version: int
    updated_at: datetime
    role: str
    request_id: str


def _etag(version: int) -> str:
    return f'"{version}"'


def _parse_if_match(raw: str | None) -> int:
    if raw is None:
        raise ApiError(
            428,
            "precondition_required",
            "Send If-Match with the current workspace revision.",
        )
    value = raw.strip()
    if value.startswith("W/"):
        value = value[2:].strip()
    value = value.strip('"')
    if not value.isdigit() or int(value) < 1:
        raise ApiError(400, "invalid_precondition", "If-Match must be the workspace revision.")
    return int(value)


def _workspace_response(view: WorkspaceView, request: Request, response: Response) -> WorkspaceResponse:
    response.headers["ETag"] = _etag(view.version)
    return WorkspaceResponse(
        id=view.id,
        name=view.name,
        timezone=view.timezone,
        kind=view.kind,
        status=view.status,
        version=view.version,
        updated_at=view.updated_at,
        role=view.role,
        request_id=request_id_of(request),
    )


def _membership_model(view: MembershipView) -> MembershipModel:
    return MembershipModel(
        workspace_id=view.workspace_id,
        name=view.name,
        timezone=view.timezone,
        kind=view.kind,
        role=view.role,
        status=view.status,
        version=view.version,
    )


@router.get(
    "/me",
    response_model=MeResponse,
    responses={401: {"model": ErrorResponse, "description": "Rejected bearer token"}},
    summary="Account context for the signed-in user",
)
async def me(request: Request, identity: Identity = Depends(active_identity)) -> MeResponse:
    async with request.app.state.db.request(user_id=identity.user_id) as connection:
        memberships = await accounts.list_memberships(connection)
    return MeResponse(
        user_id=identity.user_id,
        memberships=[_membership_model(view) for view in memberships],
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces",
    response_model=WorkspaceResponse,
    status_code=201,
    responses={
        200: {"model": WorkspaceResponse, "description": "The personal workspace already exists"},
        401: {"model": ErrorResponse, "description": "Rejected bearer token"},
    },
    summary="Create (or return) the caller's personal workspace",
)
async def create_workspace(
    payload: WorkspaceCreate,
    request: Request,
    response: Response,
    identity: Identity = Depends(active_identity),
) -> WorkspaceResponse:
    async with request.app.state.db.request(user_id=identity.user_id) as connection:
        created = await accounts.open_personal_workspace(
            connection, identity.user_id, payload.name, payload.timezone
        )
    response.status_code = 201 if created.created else 200
    return _workspace_response(created.workspace, request, response)


@router.get(
    "/workspaces/{workspace_id}",
    response_model=WorkspaceResponse,
    responses={
        401: {"model": ErrorResponse, "description": "Rejected bearer token"},
        404: {"model": ErrorResponse, "description": "Neutral not found for a foreign workspace"},
    },
    summary="Read a workspace as an active member",
)
async def read_workspace(
    workspace_id: UUID,
    request: Request,
    response: Response,
    identity: Identity = Depends(active_identity),
) -> WorkspaceResponse:
    try:
        async with request.app.state.db.request(user_id=identity.user_id, workspace_id=workspace_id) as connection:
            view = await accounts.get_workspace(connection, identity.user_id, workspace_id)
    except accounts.WorkspaceMissing as exc:
        raise ApiError(404, "not_found", "Workspace not found.") from exc
    return _workspace_response(view, request, response)


@router.patch(
    "/workspaces/{workspace_id}",
    response_model=WorkspaceResponse,
    responses={
        401: {"model": ErrorResponse, "description": "Rejected bearer token"},
        403: {"model": ErrorResponse, "description": "Member without an admin role"},
        404: {"model": ErrorResponse, "description": "Neutral not found for a foreign workspace"},
        412: {"model": ErrorResponse, "description": "Stale If-Match revision"},
        428: {"model": ErrorResponse, "description": "If-Match is required"},
    },
    summary="Edit workspace profile and defaults as owner or admin",
)
async def edit_workspace(
    workspace_id: UUID,
    payload: WorkspacePatch,
    request: Request,
    response: Response,
    if_match: str | None = Header(default=None, alias="If-Match"),
    identity: Identity = Depends(active_identity),
) -> WorkspaceResponse:
    expected = _parse_if_match(if_match)
    try:
        async with request.app.state.db.request(user_id=identity.user_id, workspace_id=workspace_id) as connection:
            view = await accounts.patch_workspace(
                connection,
                identity.user_id,
                workspace_id,
                name=payload.name,
                timezone=payload.timezone,
                expected_version=expected,
            )
    except accounts.WorkspaceMissing as exc:
        raise ApiError(404, "not_found", "Workspace not found.") from exc
    except accounts.RoleForbidden as exc:
        raise ApiError(403, "insufficient_role", "Only an owner or admin may edit this workspace.") from exc
    except accounts.VersionConflict as exc:
        raise ApiError(
            412,
            "precondition_failed",
            "The workspace changed; read it again.",
            headers={"ETag": _etag(exc.current_version)},
        ) from exc
    return _workspace_response(view, request, response)
