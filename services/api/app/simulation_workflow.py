"""Deterministic Temporal workflow driving one persistent simulation (B18).

The workflow holds no plan and no window list: it asks the simulation queue for
one step at a time, and each activity call is one committed action on the
durable plan in Postgres. A worker that dies loses at most the step it was
running; the next run reads the same plan and either verifies a committed
provider row or finishes an effect that never reached the provider. No real
provider is called.
"""
from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

STEP_TIMEOUT = timedelta(minutes=2)
STEP_CEILING = 1000
TERMINAL_STATES = ("completed", "blocked", "failed")


def step_retry() -> RetryPolicy:
    return RetryPolicy(
        maximum_attempts=4,
        initial_interval=timedelta(seconds=1),
        backoff_coefficient=2.0,
    )


@workflow.defn
class SimulationWorkflow:
    """One workflow per simulation; every step is idempotent on the ledger."""

    @workflow.run
    async def run(self, request: dict) -> dict:
        workspace_id = str(request["workspace_id"])
        simulation_id = str(request["simulation_id"])
        queue = str(request.get("task_queue", "flowforge-simulation"))
        steps = 0
        while True:
            outcome = await workflow.execute_activity(
                "simulation_step",
                {"workspace_id": workspace_id, "simulation_id": simulation_id},
                start_to_close_timeout=STEP_TIMEOUT,
                retry_policy=step_retry(),
                task_queue=queue,
            )
            steps += 1
            state = str(outcome.get("state", "running"))
            if state in TERMINAL_STATES:
                return {
                    "simulation_id": simulation_id,
                    "state": state,
                    "report_id": outcome.get("report_id"),
                    "result_digest": outcome.get("result_digest"),
                    "steps": steps,
                }
            if steps >= STEP_CEILING:
                raise RuntimeError("the simulation did not reach a terminal state")
