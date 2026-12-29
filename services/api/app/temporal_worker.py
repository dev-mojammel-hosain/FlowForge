"""Self-hosted Temporal worker for durable local analysis jobs.

Two queues are registered: `flowforge-control` dispatches leased outbox rows,
plans one bounded page of window references and starts one workflow per
analysis; `flowforge-analysis` runs the heavy per-window activities on a single
execution slot. Activities receive references only (workspace, analysis, window
and input digest) and never media bytes.

Every heavy activity claims a fenced window lease, renews it from a second
connection well inside the lease interval and writes an idempotent checkpoint,
so a worker killed mid-activity can be restarted and the same attempt completes
without duplicating a checkpoint. A completion that arrives after the fence
moved on is rejected instead of overwriting a newer attempt.

Run with `python -m app.temporal_worker`. Service discovery is loopback-only and
comes from FF_API_TEMPORAL_ADDRESS; there is no hosted fallback.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import uuid
from dataclasses import dataclass

import psycopg
from temporalio import activity
from temporalio.client import Client
from temporalio.worker import Worker

from . import analysis, simulation
from .analysis_workflow import AnalysisWorkflow
from .config import Settings
from .simulation_workflow import SimulationWorkflow

logger = logging.getLogger("flowforge.worker")

# One heavy execution slot, and one control slot that is never blocked by it.
# Both are declared here so a second heavy worker cannot be registered quietly.
CONTROL_CONCURRENCY = 1
HEAVY_CONCURRENCY = 1


@dataclass(frozen=True)
class QueueSpec:
    """What one queue registers, declared so it can be asserted without a server."""

    name: str
    role: str
    activities: tuple[str, ...]
    workflows: tuple[str, ...]
    max_concurrent_activities: int


def worker_spec(settings: Settings) -> tuple[QueueSpec, QueueSpec]:
    """The control queue and the single heavy queue, in one place."""
    return (
        QueueSpec(
            name=settings.temporal_control_queue,
            role="control",
            activities=("plan_window_page",),
            workflows=("AnalysisWorkflow",),
            max_concurrent_activities=CONTROL_CONCURRENCY,
        ),
        QueueSpec(
            name=settings.temporal_analysis_queue,
            role="heavy",
            activities=("observe_window",),
            workflows=(),
            max_concurrent_activities=HEAVY_CONCURRENCY,
        ),
    )


@contextlib.asynccontextmanager
async def worker_connection(settings: Settings, workspace_id: uuid.UUID | None):
    """One worker transaction: the narrowed role plus a transaction-local scope."""
    connection = await psycopg.AsyncConnection.connect(settings.database_url)
    try:
        async with connection.transaction():
            await connection.execute("SET LOCAL ROLE flowforge_worker")
            await connection.execute(
                "SELECT app.set_request_identity(%s::uuid, NULL)", (workspace_id,)
            )
            yield connection
    finally:
        await connection.close()


async def _lease_heartbeat(
    settings: Settings,
    workspace_id: uuid.UUID,
    window_id: uuid.UUID,
    fence: int,
    worker_id: str,
    stop: asyncio.Event,
) -> None:
    """Renew a lease on its own connection until the job ends or the fence is lost."""
    interval = max(1, int(settings.analysis_lease_renew_seconds))
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
            return
        except asyncio.TimeoutError:
            pass
        try:
            async with worker_connection(settings, workspace_id) as connection:
                alive = await analysis.renew_lease(
                    connection,
                    workspace_id=workspace_id,
                    window_id=window_id,
                    fence=fence,
                    worker_id=worker_id,
                    lease_seconds=settings.analysis_lease_seconds,
                )
        except Exception:  # noqa: BLE001 - a transient stop is retried on the next tick
            logger.warning("analysis_lease_renew_failed", exc_info=True)
            continue
        if not alive:
            return


@activity.defn
async def observe_window(request: dict) -> dict:
    """Run one window on a fenced lease; references only, never bytes."""
    settings = Settings()
    workspace_id = uuid.UUID(str(request["workspace_id"]))
    analysis_id = uuid.UUID(str(request["analysis_id"]))
    window_id = uuid.UUID(str(request["window_id"]))
    worker_id = f"temporal:{settings.temporal_analysis_queue}"
    activity.heartbeat({"window_id": str(window_id)})
    async with worker_connection(settings, workspace_id) as connection:
        claim = await analysis.claim_window(
            connection,
            workspace_id=workspace_id,
            analysis_id=analysis_id,
            window_id=window_id,
            worker_id=worker_id,
            lease_seconds=settings.analysis_lease_seconds,
        )
        if claim is None:
            # Either this window already completed (a replay) or another live
            # owner holds its lease: report what is stored, never steal it.
            stored = await analysis.window_state(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                window_id=window_id,
            )
            if stored is None:
                raise analysis.AnalysisError(404, "not_found", "Window not found.")
            return {"window_id": str(window_id), **stored, "duplicate": True}
        manifest = await analysis.load_model_manifest(connection, workspace_id)
        adapter = analysis.build_adapter(settings, manifest, workspace_id=workspace_id)
        stop = asyncio.Event()
        keeper = asyncio.create_task(
            _lease_heartbeat(settings, workspace_id, window_id, claim.fence, worker_id, stop)
        )
        try:
            outcome = await analysis.run_claimed(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                claim=claim,
                adapter=adapter,
                worker_id=worker_id,
            )
        except analysis.StaleAttempt:
            activity.heartbeat({"window_id": str(window_id), "status": "stale"})
            return {
                "window_id": str(window_id),
                "window_index": claim.window_index,
                "status": "stale",
                "coverage_ms": 0,
                "error_code": "stale_attempt",
                "result_ref": None,
            }
        finally:
            stop.set()
            keeper.cancel()
            with contextlib.suppress(BaseException):
                await keeper
    activity.heartbeat({"window_id": str(window_id), "status": outcome.status})
    return {
        "window_id": str(window_id),
        "window_index": outcome.window_index,
        "status": outcome.status,
        "coverage_ms": outcome.coverage_ms,
        "error_code": outcome.error_code,
        "result_ref": outcome.result_ref,
    }


def simulation_worker_spec(settings: Settings) -> QueueSpec:
    """The simulation queue: light ledger steps, separate from the heavy slot."""
    return QueueSpec(
        name=settings.temporal_simulation_queue,
        role="simulation",
        activities=("simulation_step",),
        workflows=("SimulationWorkflow",),
        max_concurrent_activities=1,
    )


@activity.defn
async def simulation_step(request: dict) -> dict:
    """Commit one simulation action against the durable effect ledger."""
    settings = Settings()
    workspace_id = uuid.UUID(str(request["workspace_id"]))
    simulation_id = uuid.UUID(str(request["simulation_id"]))
    async with worker_connection(settings, workspace_id) as connection:
        return await simulation.execute_step(
            connection, workspace_id=workspace_id, simulation_id=simulation_id
        )


@activity.defn
async def plan_window_page(request: dict) -> dict:
    """Materialise and return one bounded page of window references."""
    settings = Settings()
    workspace_id = uuid.UUID(str(request["workspace_id"]))
    analysis_id = uuid.UUID(str(request["analysis_id"]))
    after = int(request.get("after", -1))
    limit = int(request.get("limit") or settings.analysis_window_page_size)
    async with worker_connection(settings, workspace_id) as connection:
        page = await analysis.ensure_window_page(
            connection,
            workspace_id=workspace_id,
            analysis_id=analysis_id,
            after=after,
            limit=limit,
        )
    return page.as_references()


async def pending_workspaces(settings: Settings) -> list[uuid.UUID]:
    async with worker_connection(settings, None) as connection:
        cursor = await connection.execute("SELECT app.pending_outbox_workspaces(50)")
        return [row[0] for row in await cursor.fetchall()]


async def reap_once(settings: Settings) -> int:
    """Reclaim expired leases in bounded pages, one workspace page per pass."""
    async with worker_connection(settings, None) as connection:
        workspaces = await analysis.workspaces_with_expired_leases(connection)
    reaped = 0
    for workspace_id in workspaces:
        async with worker_connection(settings, workspace_id) as connection:
            count = await analysis.reap_expired_leases(
                connection, workspace_id=workspace_id, limit=settings.capacity_sweep_batch
            )
        reaped += count
        if count:
            logger.info("analysis_lease_reaped", extra={"event": "analysis_lease_reaped", "count": count})
    return reaped


async def dispatcher_loop(client: Client, settings: Settings) -> None:
    """Lease due rows, start one paged workflow per job and record the real outcome."""
    while True:
        try:
            await reap_once(settings)
            for workspace_id in await pending_workspaces(settings):
                async with worker_connection(settings, workspace_id) as connection:
                    jobs = await analysis.lease_outbox(connection, workspace_id=workspace_id, limit=10)
                    for job in jobs:
                        try:
                            analysis_id = uuid.UUID(str(job.payload.get("analysis_id")))
                            # Cursors and queue names only: the workflow pages the
                            # plan itself instead of receiving a job-wide array.
                            handle = await client.start_workflow(
                                AnalysisWorkflow.run,
                                {
                                    "workspace_id": str(workspace_id),
                                    "analysis_id": str(analysis_id),
                                    "cursor": -1,
                                    "page_size": settings.analysis_window_page_size,
                                    "analysis_task_queue": settings.temporal_analysis_queue,
                                    "control_task_queue": settings.temporal_control_queue,
                                },
                                id=f"analysis-{analysis_id}-{job.outbox_id}",
                                task_queue=settings.temporal_control_queue,
                            )
                            await analysis.mark_outbox_sent(
                                connection, workspace_id=workspace_id, job=job, reference=handle.id
                            )
                        except Exception:  # noqa: BLE001 - a refused start is retried with backoff
                            logger.warning("analysis_dispatch_failed", exc_info=True)
                            await analysis.release_outbox(
                                connection,
                                workspace_id=workspace_id,
                                job=job,
                                delay_seconds=min(2**job.attempts, 60),
                            )
        except Exception:  # noqa: BLE001 - the loop must survive a transient database stop
            logger.warning("analysis_dispatcher_iteration_failed", exc_info=True)
        await asyncio.sleep(1)


async def main() -> None:
    logging.basicConfig(level=os.environ.get("FF_API_LOG_LEVEL", "INFO"))
    settings = Settings()
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
    )
    control_spec, heavy_spec = worker_spec(settings)
    simulation_spec = simulation_worker_spec(settings)
    control = Worker(
        client,
        task_queue=control_spec.name,
        workflows=[AnalysisWorkflow],
        activities=[plan_window_page],
        max_concurrent_activities=control_spec.max_concurrent_activities,
    )
    heavy = Worker(
        client,
        task_queue=heavy_spec.name,
        activities=[observe_window],
        max_concurrent_activities=heavy_spec.max_concurrent_activities,
    )
    simulator = Worker(
        client,
        task_queue=simulation_spec.name,
        workflows=[SimulationWorkflow],
        activities=[simulation_step],
        max_concurrent_activities=simulation_spec.max_concurrent_activities,
    )
    await asyncio.gather(
        control.run(), heavy.run(), simulator.run(), dispatcher_loop(client, settings)
    )


if __name__ == "__main__":
    asyncio.run(main())
