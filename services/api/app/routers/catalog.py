"""Permitted capability catalog reads under /api/v1.

A member sees only active, latest card revisions for the requested app, filtered
by a supported profile and a lexical term. Cards are reference material; the
response never includes tenant evidence or secret values.
"""
from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from .. import accounts, media
from .. import proposals as catalog_service
from ..auth import Identity
from ..dependencies import active_identity
from ..errors import ApiError, ErrorResponse, request_id_of

router = APIRouter(prefix="/api/v1", tags=["catalog"])


class CapabilityCardModel(BaseModel):
    capability_id: UUID
    app: str
    key: str
    op: str
    version: int
    title: str
    description: str
    profiles: list[str]
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    doc_version: str


class CatalogModel(BaseModel):
    app: str
    cards: list[CapabilityCardModel]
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
    "/workspaces/{workspace_id}/catalog",
    response_model=CatalogModel,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Read permitted capability cards for a reference app",
)
async def read_catalog(
    workspace_id: UUID,
    request: Request,
    app: Literal["invoice-intake", "lead-qualification"] = Query(default="invoice-intake"),
    q: str | None = Query(default=None, max_length=120),
    profile: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=50),
    identity: Identity = Depends(active_identity),
) -> CatalogModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            cards = await catalog_service.catalog(
                connection,
                identity.user_id,
                workspace_id,
                app=app,
                q=q,
                profile=profile,
                limit=limit,
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return CatalogModel(
        app=app,
        cards=[CapabilityCardModel(**card) for card in cards],
        request_id=request_id_of(request),
    )
