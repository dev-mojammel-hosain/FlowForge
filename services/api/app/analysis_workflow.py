"""The deterministic Temporal workflow definition.

This module is imported inside Temporal's workflow sandbox, so it imports only
the workflow API and standard-library time helpers. Activities are addressed by
name, which keeps database, HTTP and subprocess imports out of the sandbox.

The workflow is paged (R06). It never receives a job-wide array of windows: it
asks the control queue for one page of at most 100 window references after a
cursor, observes them on the heavy queue, and rolls its history over with
Continue-As-New carrying the cursor, the integer counts and the last result
reference only. An in-flight history started before the paged definition still
replays: a request that carries a windows array and no cursor takes the
original sequential branch unchanged.
"""
from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

PAGE_SIZE_LIMIT = 100
DEFAULT_PAGE_SIZE = 100

OBSERVE_TIMEOUT = timedelta(minutes=10)
OBSERVE_HEARTBEAT = timedelta(seconds=60)
PLAN_TIMEOUT = timedelta(minutes=2)


def observe_retry() -> RetryPolicy:
    return RetryPolicy(
        maximum_attempts=3,
        initial_interval=timedelta(seconds=1),
        backoff_coefficient=2.0,
        non_retryable_error_types=["ObservationUnavailable"],
    )


def plan_retry() -> RetryPolicy:
    return RetryPolicy(
        maximum_attempts=5,
        initial_interval=timedelta(seconds=1),
        backoff_coefficient=2.0,
    )


def is_legacy_request(request: dict) -> bool:
    """A pre-R06 history carries a windows array and no cursor."""
    return "windows" in request and "cursor" not in request


def initial_state(request: dict) -> dict:
    """The state a run starts from, and the payload a rollover carries."""
    page_size = int(request.get("page_size") or DEFAULT_PAGE_SIZE)
    page_size = max(1, min(page_size, PAGE_SIZE_LIMIT))
    counts = request.get("counts") or {}
    return {
        "workspace_id": str(request["workspace_id"]),
        "analysis_id": str(request["analysis_id"]),
        "cursor": int(request.get("cursor", -1)),
        "page_size": page_size,
        "pages_per_run": max(1, int(request.get("pages_per_run", 1))),
        "analysis_task_queue": str(request.get("analysis_task_queue", "flowforge-analysis")),
        "control_task_queue": str(request.get("control_task_queue", "flowforge-control")),
        "pages_this_run": int(request.get("pages_this_run", 0)),
        "counts": {
            "pages": int(counts.get("pages", 0)),
            "windows": int(counts.get("windows", 0)),
            "succeeded": int(counts.get("succeeded", 0)),
            "failed": int(counts.get("failed", 0)),
            "unavailable": int(counts.get("unavailable", 0)),
        },
        "last_result_ref": request.get("last_result_ref"),
    }


def next_step(state: dict, page: dict) -> tuple[str, dict]:
    """Decide after one page: finish, roll over, or loop on.

    Everything in the returned state is a cursor, an integer count or a single
    reference, so a rollover never carries a growing array of windows.
    """
    next_cursor = page.get("next_cursor")
    if page.get("done") or next_cursor is None:
        return "finish", {
            "analysis_id": state["analysis_id"],
            "state": "complete",
            "counts": dict(state["counts"]),
            "last_result_ref": state.get("last_result_ref"),
        }
    carried = dict(state)
    carried["counts"] = dict(state["counts"])
    carried["cursor"] = int(next_cursor)
    if int(state.get("pages_this_run", 0)) >= int(state.get("pages_per_run", 1)):
        carried["pages_this_run"] = 0
        return "continue", carried
    return "loop", carried


@workflow.defn
class AnalysisWorkflow:
    """One workflow per analysis; each window retries on its own."""

    @workflow.run
    async def run(self, request: dict) -> dict:
        if is_legacy_request(request):
            # An in-flight history started before R06 replays this branch exactly.
            return await self._legacy(request)
        return await self._paged(request)

    async def _legacy(self, request: dict) -> dict:
        results: list[dict] = []
        for window in request.get("windows", []):
            outcome = await workflow.execute_activity(
                "observe_window",
                {
                    "workspace_id": request["workspace_id"],
                    "analysis_id": request["analysis_id"],
                    "window_id": window["window_id"],
                    "input_digest": window["input_digest"],
                },
                start_to_close_timeout=OBSERVE_TIMEOUT,
                heartbeat_timeout=OBSERVE_HEARTBEAT,
                retry_policy=observe_retry(),
                task_queue=str(request.get("analysis_task_queue", "flowforge-analysis")),
            )
            results.append(outcome)
            if outcome.get("status") == "unavailable":
                break
        return {"analysis_id": request["analysis_id"], "windows": results}

    async def _paged(self, request: dict) -> dict:
        state = initial_state(request)
        while True:
            page = await workflow.execute_activity(
                "plan_window_page",
                {
                    "workspace_id": state["workspace_id"],
                    "analysis_id": state["analysis_id"],
                    "after": state["cursor"],
                    "limit": state["page_size"],
                },
                start_to_close_timeout=PLAN_TIMEOUT,
                retry_policy=plan_retry(),
                task_queue=state["control_task_queue"],
            )
            stop = False
            for window in page.get("windows", []):
                state["counts"]["windows"] += 1
                outcome = await workflow.execute_activity(
                    "observe_window",
                    {
                        "workspace_id": state["workspace_id"],
                        "analysis_id": state["analysis_id"],
                        "window_id": window["window_id"],
                        "input_digest": window["input_digest"],
                        "window_index": window["window_index"],
                    },
                    start_to_close_timeout=OBSERVE_TIMEOUT,
                    heartbeat_timeout=OBSERVE_HEARTBEAT,
                    retry_policy=observe_retry(),
                    task_queue=state["analysis_task_queue"],
                )
                status = str(outcome.get("status", "unknown"))
                if status == "succeeded":
                    state["counts"]["succeeded"] += 1
                elif status == "unavailable":
                    state["counts"]["unavailable"] += 1
                elif status == "failed":
                    state["counts"]["failed"] += 1
                if outcome.get("result_ref"):
                    state["last_result_ref"] = str(outcome["result_ref"])
                if status == "unavailable":
                    stop = True
                    break
            state["counts"]["pages"] += 1
            state["pages_this_run"] = int(state.get("pages_this_run", 0)) + 1
            if stop:
                return {
                    "analysis_id": state["analysis_id"],
                    "state": "unavailable",
                    "counts": dict(state["counts"]),
                    "last_result_ref": state.get("last_result_ref"),
                }
            decision, payload = next_step(state, page)
            if decision == "finish":
                return payload
            state = payload
            if decision == "continue":
                workflow.continue_as_new(payload)
