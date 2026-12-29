"""Bounded import routes under /api/v1.

Admission reserves capacity, parts are written as raw bodies with an exact
length and digest, and completion returns the verified hash. Every refusal is a
typed code; a low-space refusal is recoverable and creates nothing.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field

from .. import accounts, media
from ..auth import Identity
from ..dependencies import active_identity
from ..errors import ApiError, ErrorResponse, request_id_of

router = APIRouter(prefix="/api/v1", tags=["media"])


class UploadLimits(BaseModel):
    volume: str
    usable_bytes: int
    reserved_bytes: int
    used_bytes: int
    reserve_bytes: int
    available_bytes: int
    part_size: int
    eligible_destinations: list[str]
    generation: int
    request_id: str


class AdmissionRequest(BaseModel):
    declared_bytes: int = Field(gt=0, le=8_589_934_592)
    part_size: int | None = Field(default=None, ge=1024, le=media.MAX_PART_BYTES)


class AdmissionResponse(BaseModel):
    asset_id: UUID
    session_id: UUID
    generation: int
    part_size: int
    locator: str
    available_bytes: int
    request_id: str


class EpochModel(BaseModel):
    epoch: int
    state: str
    total_bytes: int | None
    part_count: int | None
    manifest_sha256: str | None
    source_sha256: str | None
    probe: dict[str, Any]


class DecisionSummary(BaseModel):
    state: str
    revision: int | None
    at: datetime | None


class AssetResponse(BaseModel):
    asset_id: UUID
    state: str
    declared_bytes: int
    verified_bytes: int | None
    sha256: str | None
    session_state: str
    part_size: int
    epoch: EpochModel | None
    approval: DecisionSummary | None
    consent: DecisionSummary | None
    request_id: str


class PartReceiptModel(BaseModel):
    ordinal: int
    offset: int
    length: int
    sha256: str
    receipt: UUID
    duplicate: bool
    request_id: str


class OpenEpochRequest(BaseModel):
    codec: str = Field(min_length=1, max_length=32)


class CloseEpochRequest(BaseModel):
    total_bytes: int = Field(gt=0)
    part_count: int = Field(gt=0, le=100_000)
    index_revision: int = Field(default=1, ge=1)
    expected_sha256: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")


class CompletionModel(BaseModel):
    asset_id: UUID
    epoch: int
    verified_bytes: int
    sha256: str
    manifest_sha256: str
    probe: dict[str, Any]
    file_name: str
    request_id: str


class CompleteRequest(BaseModel):
    epoch: int = Field(default=1, ge=1)


class PartsResponse(BaseModel):
    parts: list[PartReceiptModel]
    missing: list[dict[str, int]]
    declared_bytes: int
    request_id: str


def _epoch_model(view: media.EpochView) -> EpochModel:
    return EpochModel(
        epoch=view.epoch,
        state=view.state,
        total_bytes=view.total_bytes,
        part_count=view.part_count,
        manifest_sha256=view.manifest_sha256,
        source_sha256=view.source_sha256,
        probe=view.probe,
    )


async def _guarded(request: Request, workspace_id: UUID, identity: Identity, work: Any) -> Any:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            return await work(connection)
    except accounts.WorkspaceMissing as exc:
        raise ApiError(404, "not_found", "Workspace not found.") from exc
    except accounts.RoleForbidden as exc:
        raise ApiError(403, "insufficient_role", "Only a builder or above may import a recording.") from exc
    except media.MediaError as exc:
        raise ApiError(exc.status_code, exc.code, exc.message) from exc


@router.get(
    "/workspaces/{workspace_id}/upload-limits",
    response_model=UploadLimits,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Report local capacity, part size and eligible destinations",
)
async def upload_limits(
    workspace_id: UUID, request: Request, identity: Identity = Depends(active_identity)
) -> UploadLimits:
    settings = request.app.state.settings

    async def work(connection: Any) -> media.VolumeSnapshot:
        role = await accounts._membership_role(connection, workspace_id, identity.user_id)
        if role is None:
            raise accounts.WorkspaceMissing()
        return await media.volume_snapshot(connection, settings)

    snapshot: media.VolumeSnapshot = await _guarded(request, workspace_id, identity, work)
    return UploadLimits(
        volume=snapshot.volume,
        usable_bytes=snapshot.usable_bytes,
        reserved_bytes=snapshot.reserved_bytes,
        used_bytes=snapshot.used_bytes,
        reserve_bytes=snapshot.reserve_bytes,
        available_bytes=snapshot.available_bytes,
        part_size=settings.media_part_size_bytes,
        eligible_destinations=["local"],
        generation=1,
        request_id=request_id_of(request),
    )



@router.post(
    "/workspaces/{workspace_id}/assets",
    response_model=AdmissionResponse,
    status_code=201,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        507: {"model": ErrorResponse, "description": "Recoverable low space; nothing was created"},
    },
    summary="Admit a recording and reserve its bytes",
)
async def create_asset(
    workspace_id: UUID,
    payload: AdmissionRequest,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> AdmissionResponse:
    settings = request.app.state.settings
    part_size = payload.part_size or settings.media_part_size_bytes

    async def work(connection: Any) -> media.Admission:
        return await media.admit(
            connection,
            settings,
            identity.user_id,
            workspace_id,
            declared_bytes=payload.declared_bytes,
            part_size=part_size,
        )

    admission: media.Admission = await _guarded(request, workspace_id, identity, work)
    return AdmissionResponse(
        asset_id=admission.asset_id,
        session_id=admission.session_id,
        generation=admission.generation,
        part_size=admission.part_size,
        locator=admission.locator,
        available_bytes=admission.volume.available_bytes,
        request_id=request_id_of(request),
    )


@router.get(
    "/workspaces/{workspace_id}/assets/{asset_id}",
    response_model=AssetResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Read one recording's accepted and verified state",
)
async def read_asset(
    workspace_id: UUID,
    asset_id: UUID,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> AssetResponse:
    async def work(connection: Any) -> tuple[tuple, tuple | None, tuple | None, tuple | None]:
        return await media.read_asset(connection, identity.user_id, workspace_id, asset_id)

    row, epoch, approval, consent = await _guarded(request, workspace_id, identity, work)
    return AssetResponse(
        asset_id=row[0],
        state=row[3],
        declared_bytes=int(row[2]),
        verified_bytes=None if row[5] is None else int(row[5]),
        sha256=row[6],
        session_state=row[9],
        part_size=int(row[8]),
        epoch=None
        if epoch is None
        else EpochModel(
            epoch=int(epoch[0]),
            state=epoch[1],
            total_bytes=None if epoch[2] is None else int(epoch[2]),
            part_count=None if epoch[3] is None else int(epoch[3]),
            manifest_sha256=epoch[4],
            source_sha256=epoch[5],
            probe=epoch[6],
        ),
        approval=None
        if approval is None
        else DecisionSummary(state=approval[0], revision=int(approval[1]), at=approval[2]),
        consent=None
        if consent is None
        else DecisionSummary(state=consent[0], revision=int(consent[1]), at=consent[2]),
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces/{workspace_id}/assets/{asset_id}/epochs",
    response_model=EpochModel,
    status_code=201,
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Open the recording epoch",
)
async def open_epoch(
    workspace_id: UUID,
    asset_id: UUID,
    payload: OpenEpochRequest,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> EpochModel:
    async def work(connection: Any) -> media.EpochView:
        return await media.open_epoch(
            connection, identity.user_id, workspace_id, asset_id, codec=payload.codec
        )

    view: media.EpochView = await _guarded(request, workspace_id, identity, work)
    return _epoch_model(view)


@router.put(
    "/workspaces/{workspace_id}/assets/{asset_id}/epochs/{epoch}/parts/{ordinal}",
    response_model=PartReceiptModel,
    status_code=201,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
    },
    summary="Write one part with an exact length and digest",
)
async def put_part(
    workspace_id: UUID,
    asset_id: UUID,
    epoch: int,
    ordinal: int,
    request: Request,
    response: Response,
    offset: int = Query(ge=0),
    length: int = Query(gt=0, le=media.MAX_PART_BYTES),
    sha256: str = Query(pattern="^[a-f0-9]{64}$"),
    identity: Identity = Depends(active_identity),
) -> PartReceiptModel:
    settings = request.app.state.settings
    declared_length = request.headers.get("content-length")
    if declared_length is not None and declared_length.isdigit() and int(declared_length) != length:
        raise ApiError(400, "length_mismatch", "Content-Length does not match the declared length.")
    body = await request.body()
    if len(body) != length:
        raise ApiError(400, "length_mismatch", "The body length does not match the declared length.")

    async def work(connection: Any) -> media.PartReceipt:
        return await media.put_part(
            connection,
            settings,
            identity.user_id,
            workspace_id,
            asset_id,
            epoch,
            ordinal,
            offset=offset,
            length=length,
            sha256=sha256,
            body=body,
        )

    receipt: media.PartReceipt = await _guarded(request, workspace_id, identity, work)
    response.status_code = 200 if receipt.duplicate else 201
    return PartReceiptModel(
        ordinal=receipt.ordinal,
        offset=receipt.offset,
        length=receipt.length,
        sha256=receipt.sha256,
        receipt=receipt.receipt,
        duplicate=receipt.duplicate,
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces/{workspace_id}/assets/{asset_id}/epochs/{epoch}/close",
    response_model=EpochModel,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Seal the ordered parts into a manifest",
)
async def close_epoch(
    workspace_id: UUID,
    asset_id: UUID,
    epoch: int,
    payload: CloseEpochRequest,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> EpochModel:
    async def work(connection: Any) -> media.EpochView:
        return await media.close_epoch(
            connection,
            identity.user_id,
            workspace_id,
            asset_id,
            epoch,
            total_bytes=payload.total_bytes,
            part_count=payload.part_count,
            index_revision=payload.index_revision,
            expected_sha256=payload.expected_sha256,
        )

    view: media.EpochView = await _guarded(request, workspace_id, identity, work)
    return _epoch_model(view)


@router.get(
    "/workspaces/{workspace_id}/assets/{asset_id}/parts",
    response_model=PartsResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="List accepted parts and the exact missing ranges",
)
async def list_parts(
    workspace_id: UUID,
    asset_id: UUID,
    request: Request,
    epoch: int = Query(default=1, ge=1),
    identity: Identity = Depends(active_identity),
) -> PartsResponse:
    async def work(connection: Any) -> tuple[list[tuple], list[dict[str, int]], int]:
        return await media.list_parts(
            connection, identity.user_id, workspace_id, asset_id, epoch_number=epoch
        )

    parts, gaps, declared = await _guarded(request, workspace_id, identity, work)
    return PartsResponse(
        parts=[
            PartReceiptModel(
                ordinal=int(part[0]),
                offset=int(part[1]),
                length=int(part[2]),
                sha256=part[3],
                receipt=part[4],
                duplicate=False,
                request_id=request_id_of(request),
            )
            for part in parts
        ],
        missing=gaps,
        declared_bytes=declared,
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces/{workspace_id}/assets/{asset_id}/complete",
    response_model=CompletionModel,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    summary="Reconstruct and verify the recorded source",
)
async def complete_asset(
    workspace_id: UUID,
    asset_id: UUID,
    payload: CompleteRequest,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> CompletionModel:
    completion = await _complete(request, workspace_id, asset_id, payload.epoch, identity)
    return CompletionModel(
        asset_id=completion.asset_id,
        epoch=completion.epoch,
        verified_bytes=completion.verified_bytes,
        sha256=completion.sha256,
        manifest_sha256=completion.manifest_sha256,
        probe=completion.probe,
        file_name=completion.file_name,
        request_id=request_id_of(request),
    )


async def _complete(
    request: Request, workspace_id: UUID, asset_id: UUID, epoch: int, identity: Identity
) -> media.Completion:
    settings = request.app.state.settings

    async def work(connection: Any) -> media.Completion:
        return await media.complete(
            connection, settings, identity.user_id, workspace_id, asset_id, epoch
        )

    completion: media.Completion = await _guarded(request, workspace_id, identity, work)
    return completion
