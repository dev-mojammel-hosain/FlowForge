"""Persistent local simulation and immutable test reports (B18).

A builder runs one compiled draft revision against saved scenarios. The
simulation writes only to the isolated local substitute: no provider, connector
or credential is contacted. The command is refused without an explicit
confirmation, for a stale draft revision, for an uncompilable draft and for any
effect target the substitute does not know. The report is immutable and readable
by an authorized member.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from .. import accounts, simulation
from ..auth import Identity
from ..dependencies import active_identity
from ..errors import ApiError, ErrorResponse, FieldIssue, request_id_of

logger = logging.getLogger("flowforge.api")
router = APIRouter(prefix="/api/v1", tags=["simulations"])


class SimulateRequest(BaseModel):
    draft_revision: int = Field(ge=1)
    scenario_ids: list[UUID] = Field(min_length=1, max_length=20)
    confirm: str = ""


class EffectModel(BaseModel):
    slot: int
    node: str
    kind: str
    provider: str
    target: str
    business_key: str | None
    state: str
    marker: str | None
    receipt_id: UUID | None
    receipt_digest: str | None
    attempts: int
    request_digest: str
    text: str | None


class BranchModel(BaseModel):
    node: str
    operator: str
    operand_value: Any = None
    threshold_minor: int | None
    result: bool
    taken: str
    next: str | None


class ScenarioActualModel(BaseModel):
    status: str
    path: list[str]
    rows: int
    messages: int
    effects: list[EffectModel]


class ScenarioResultModel(BaseModel):
    scenario_id: UUID
    name: str
    status: str
    reason: str | None
    inputs_digest: str
    path: list[str]
    branch: BranchModel | None
    branches: list[BranchModel]
    expected: dict[str, Any]
    actual: ScenarioActualModel
    differences: list[dict[str, Any]]
    skipped: list[dict[str, Any]]


class CostsModel(BaseModel):
    provider_calls: int
    billable_calls: int
    simulated_effects: int
    verified_effects: int
    rows: int
    messages: int


class SimulationReportModel(BaseModel):
    report_id: UUID
    simulation_id: UUID
    flow_id: UUID
    workspace_id: UUID
    draft_revision: int
    verifier: str
    status: str
    request_digest: str | None
    result_digest: str
    scenarios: list[ScenarioResultModel]
    costs: CostsModel
    created_at: datetime
    request_id: str


def _reject(error: Exception) -> ApiError:
    if isinstance(error, accounts.WorkspaceMissing):
        return ApiError(404, "not_found", "Workspace not found.")
    if isinstance(error, accounts.RoleForbidden):
        return ApiError(403, "insufficient_role", "Only a builder or above may simulate a flow.")
    if isinstance(error, simulation.SimulationError):
        if error.status_code == 412 and error.current_revision is not None:
            return ApiError(
                error.status_code,
                error.code,
                error.message,
                headers={"ETag": f'"{error.current_revision}"'},
            )
        if error.issues:
            return ApiError(
                error.status_code,
                error.code,
                error.message,
                field_issues=[
                    FieldIssue(
                        field=str(item.get("path", "body")),
                        code=str(item.get("code", "invalid")),
                        message=str(item.get("message", "Invalid value.")),
                    )
                    for item in error.issues[:29]
                ],
            )
        return ApiError(error.status_code, error.code, error.message)
    logger.exception(
        "simulation_route_failed",
        extra={"event": "simulation_route_failed", "code": type(error).__name__},
    )
    return ApiError(500, "unexpected", "The request could not be completed.")


def _model(report: dict[str, Any], workspace_id: UUID, request: Request) -> SimulationReportModel:
    return SimulationReportModel(
        report_id=report["report_id"],
        simulation_id=report["simulation_id"],
        flow_id=report["flow_id"],
        workspace_id=workspace_id,
        draft_revision=report["draft_revision"],
        verifier=report["verifier"],
        status=report["status"],
        request_digest=report.get("request_digest"),
        result_digest=report["result_digest"],
        scenarios=[
            ScenarioResultModel(
                scenario_id=item["scenario_id"],
                name=item["name"],
                status=item["status"],
                reason=item.get("reason"),
                inputs_digest=item["inputs_digest"],
                path=item["path"],
                branch=None if item.get("branch") is None else BranchModel(**item["branch"]),
                branches=[BranchModel(**row) for row in item.get("branches") or []],
                expected=item["expected"],
                actual=ScenarioActualModel(
                    status=item["actual"]["status"],
                    path=item["actual"]["path"],
                    rows=item["actual"]["rows"],
                    messages=item["actual"]["messages"],
                    effects=[EffectModel(**effect) for effect in item["actual"]["effects"]],
                ),
                differences=item["differences"],
                skipped=item["skipped"],
            )
            for item in report["scenarios"]
        ],
        costs=CostsModel(**report["costs"]),
        created_at=report["created_at"],
        request_id=request_id_of(request),
    )


@router.post(
    "/workspaces/{workspace_id}/flows/{flow_id}/simulate",
    response_model=SimulationReportModel,
    status_code=201,
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        412: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    summary="Run one compiled draft revision against saved scenarios in the local substitute",
)
async def simulate_flow(
    workspace_id: UUID,
    flow_id: UUID,
    payload: SimulateRequest,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> SimulationReportModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            job = await simulation.start_simulation(
                connection,
                identity.user_id,
                workspace_id,
                flow_id,
                draft_revision=payload.draft_revision,
                scenario_ids=payload.scenario_ids,
                confirm=payload.confirm,
            )
            report_id = job.report_id
            if report_id is None:
                outcome = await simulation.run_simulation(
                    connection, workspace_id=workspace_id, simulation_id=job.simulation_id
                )
                if outcome.get("report_id") is None:
                    raise simulation.SimulationError(
                        409, "simulation_unfinished", "The simulation did not reach a report."
                    )
                report_id = UUID(str(outcome["report_id"]))
            report = await simulation.read_report(
                connection, identity.user_id, workspace_id, report_id
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return _model(report, workspace_id, request)


@router.get(
    "/workspaces/{workspace_id}/test-reports/{report_id}",
    response_model=SimulationReportModel,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    summary="Read one immutable simulation report",
)
async def read_test_report(
    workspace_id: UUID,
    report_id: UUID,
    request: Request,
    identity: Identity = Depends(active_identity),
) -> SimulationReportModel:
    try:
        async with request.app.state.db.request(
            user_id=identity.user_id, workspace_id=workspace_id
        ) as connection:
            report = await simulation.read_report(
                connection, identity.user_id, workspace_id, report_id
            )
    except Exception as error:  # noqa: BLE001
        raise _reject(error) from error
    return _model(report, workspace_id, request)
