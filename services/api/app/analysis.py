"""Durable local analysis jobs: deterministic identity, windows and checkpoints.

An analysis is addressed by a deterministic id derived from the workspace, the
verified asset generation, the revision and the stage, so a repeated request
resumes one row instead of starting a second job. Media is analysed as disjoint
60-second cores with at most two seconds of context on either side; context is
never counted as observed coverage.

The coverage plan is paged (R06). The analysis row keeps the durable source
descriptor, the coverage plan and a page cursor, so a long recording is
materialised one page of at most 100 windows at a time instead of inserting
every window in one request; a workflow carries only a cursor and result
references between runs. There is no job-wide window ceiling: the page size is
the safety limit.

Admission is bounded (R06). A waiting slot is charged once per analysis request,
deduplicated before it is charged, and released exactly once at a terminal
state. A refusal names only the caller's own queue state.

Every worker write is fenced (R06). A claim takes a new attempt identity and a
monotonically increasing fence, and renew, retry, result writes, promotion and
finish all have to present it, so a late completion from a superseded attempt is
rejected even when a process name is reused. A checkpoint stays unique per
attempt and stage, so a worker restarted midway through an activity records the
same row and then completes it. Output references are merged back onto the
analysis so each contributing observation is traceable to its window.

Observation adapters are local only. The simulated adapter is an explicit
synthetic fixture; the local adapter refuses to run without an accepted model
manifest, provisioned weights and a configured local command, and never falls
back to a network provider.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Protocol, Sequence

from psycopg import AsyncConnection, AsyncCursor
from psycopg.types.json import Jsonb

from . import accounts, decoder, media, sources

logger = logging.getLogger("flowforge.analysis")

BUILDER_ROLES = frozenset({"owner", "admin", "builder"})
CORE_MS = 60_000
CONTEXT_MS = 2_000
DEFAULT_PAGE = 50
MAX_PAGE = 100
# The page-size safety limit: inserts and references of a coverage plan move at
# most this many windows at a time.
WINDOW_PAGE_SIZE = 100
LEASE_SECONDS = 30
LEASE_RENEW_SECONDS = 10
DEFAULT_WAITING_PER_WORKSPACE = 2
DEFAULT_WAITING_HOST = 8
RETRY_AFTER_SECONDS = 30
TERMINAL_STATES = frozenset({"completed", "partial", "failed", "unavailable"})


class AnalysisError(media.MediaError):
    """Refused analysis operation with a stable code and status."""


@dataclass(frozen=True)
class WindowPlan:
    window_id: uuid.UUID
    window_index: int
    core_start_ms: int
    core_end_ms: int
    context_start_ms: int
    context_end_ms: int
    input_digest: str

    @property
    def core_ms(self) -> int:
        return self.core_end_ms - self.core_start_ms


@dataclass(frozen=True)
class AnalysisView:
    analysis_id: uuid.UUID
    asset_id: uuid.UUID
    asset_generation: int
    revision: int
    stage: str
    state: str
    error_code: str | None
    duration_ms: int
    consent_revision: int
    questions: list[str]
    progress: dict[str, Any]
    result_links: dict[str, Any]
    windows: list[WindowPlan]
    created: bool


@dataclass(frozen=True)
class CoveragePage:
    analysis_id: uuid.UUID
    state: str
    progress: dict[str, Any]
    windows: list[dict[str, Any]]
    expected_ranges: list[dict[str, int]]
    observed_ranges: list[dict[str, int]]
    gaps: list[dict[str, Any]]
    failures: list[dict[str, Any]]
    next_cursor: int | None


@dataclass(frozen=True)
class RetryResult:
    analysis_id: uuid.UUID
    window_id: uuid.UUID
    job_id: uuid.UUID
    attempt: int
    state: str


@dataclass(frozen=True)
class WindowRun:
    window_id: uuid.UUID
    window_index: int
    status: str
    coverage_ms: int
    error_code: str | None
    result_ref: str | None
    duplicate: bool


@dataclass(frozen=True)
class RunReport:
    analysis_id: uuid.UUID
    state: str
    attempted: int
    succeeded: int
    failed: int
    unavailable: int


@dataclass(frozen=True)
class CoveragePlan:
    """The durable descriptor every window reference is derived from.

    Nothing here is a list of windows: the total and each window's id, bounds
    and digest are computed from these fields, so a worker that resumes at a
    cursor derives byte-identical references after a restart or a schema roll.
    """

    analysis_id: uuid.UUID
    duration_ms: int
    source_sha256: str
    revision: int
    stage: str
    core_ms: int
    context_ms: int
    windows_total: int
    page_size: int

    def as_json(self) -> dict[str, Any]:
        return {
            "version": 1,
            "core_ms": self.core_ms,
            "context_ms": self.context_ms,
            "windows_total": self.windows_total,
            "page_size": self.page_size,
            "source_sha256": self.source_sha256,
            "revision": self.revision,
            "stage": self.stage,
            "duration_ms": self.duration_ms,
        }

    def window(self, index: int) -> WindowPlan:
        return _plan_window(
            analysis_id=self.analysis_id,
            source_sha256=self.source_sha256,
            revision=self.revision,
            stage=self.stage,
            duration_ms=self.duration_ms,
            index=index,
            core_ms=self.core_ms,
            context_ms=self.context_ms,
        )

    def page(self, after: int = -1, limit: int = WINDOW_PAGE_SIZE) -> list[WindowPlan]:
        bounded = max(1, min(int(limit), MAX_PAGE))
        first = max(0, int(after) + 1)
        last = min(self.windows_total, first + bounded)
        return [self.window(index) for index in range(first, last)]


@dataclass(frozen=True)
class WindowPage:
    """One page of window references: identifiers, indexes and digests only."""

    analysis_id: uuid.UUID
    after: int
    next_cursor: int | None
    windows_total: int
    done: bool
    windows: list[dict[str, Any]]

    def as_references(self) -> dict[str, Any]:
        return {
            "analysis_id": str(self.analysis_id),
            "windows": self.windows,
            "next_cursor": self.next_cursor,
            "windows_total": self.windows_total,
            "done": self.done,
        }


@dataclass(frozen=True)
class WindowClaim:
    """One fenced claim: the attempt identity and monotonic fence a write needs."""

    window_id: uuid.UUID
    window_index: int
    core_start_ms: int
    core_end_ms: int
    context_start_ms: int
    context_end_ms: int
    input_digest: str
    attempt: int
    fence: int
    attempt_identity: uuid.UUID
    lease_owner: str

    @property
    def core_ms(self) -> int:
        return self.core_end_ms - self.core_start_ms

    def plan(self) -> WindowPlan:
        return WindowPlan(
            window_id=self.window_id,
            window_index=self.window_index,
            core_start_ms=self.core_start_ms,
            core_end_ms=self.core_end_ms,
            context_start_ms=self.context_start_ms,
            context_end_ms=self.context_end_ms,
            input_digest=self.input_digest,
        )


@dataclass(frozen=True)
class Admission:
    """The decision for one admission request; never another tenant's numbers."""

    result: str
    own_waiting: int
    queue_position: int | None
    retry_after_seconds: int

    @property
    def admitted(self) -> bool:
        return self.result in {"admitted", "duplicate"}


class AnalysisCapacityError(media.MediaError):
    """A retryable admission refusal with guidance and the caller's own queue."""

    def __init__(self, reason: str, *, retry_after_seconds: int, own_waiting: int) -> None:
        message = (
            f"Analysis capacity is full for this installation ({reason}); nothing was queued. "
            f"Retry after {retry_after_seconds} seconds. "
            f"Waiting jobs in this workspace: {own_waiting}."
        )
        super().__init__(429, "analysis_capacity", message)
        self.reason = reason
        self.retry_after_seconds = retry_after_seconds
        self.own_waiting = own_waiting


class StaleAttempt(AnalysisError):
    """A write arrived from an attempt whose fence was superseded."""

    def __init__(self, message: str = "This window attempt was superseded by a newer claim.") -> None:
        super().__init__(409, "stale_attempt", message)


class ObservationUnavailable(Exception):
    """No configured local observation activity; the job stops as unavailable."""

    def __init__(self, code: str = "observation_unavailable", message: str | None = None) -> None:
        super().__init__(message or "The local observation activity is not configured.")
        self.code = code


class ObservationAdapter(Protocol):
    name: str

    async def observe(self, window: WindowPlan, *, analysis_id: uuid.UUID) -> dict[str, Any]:
        ...


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


async def _executemany(
    connection: AsyncConnection, sql: str, rows: Sequence[Sequence[object]]
) -> None:
    """One statement repeated over a bounded page of rows on a cursor."""
    if not rows:
        return
    async with connection.cursor() as cursor:
        await cursor.executemany(sql, rows)


async def _role(connection: AsyncConnection, workspace_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    return await accounts._membership_role(connection, workspace_id, user_id)


def analysis_id_for(
    workspace_id: uuid.UUID, asset_id: uuid.UUID, generation: int, revision: int, stage: str
) -> uuid.UUID:
    """The deterministic identity a repeated request must resolve to."""
    return uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"flowforge/analysis/{workspace_id}/{asset_id}/{generation}/{revision}/{stage}",
    )


def window_id_for(analysis_id: uuid.UUID, index: int) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/analysis-window/{analysis_id}/{index}")


def windows_total(duration_ms: int, *, core_ms: int = CORE_MS) -> int:
    """How many disjoint cores a measured duration needs; never estimated from bytes."""
    if isinstance(duration_ms, bool) or not isinstance(duration_ms, int) or duration_ms < 1:
        raise AnalysisError(422, "invalid_duration", "A recording must have a positive measured duration.")
    if core_ms < 1 or core_ms > CORE_MS * 60:
        raise AnalysisError(422, "invalid_plan", "The coverage plan core length is out of range.")
    return -(-duration_ms // core_ms)


def _plan_window(
    *,
    analysis_id: uuid.UUID,
    source_sha256: str,
    revision: int,
    stage: str,
    duration_ms: int,
    index: int,
    core_ms: int = CORE_MS,
    context_ms: int = CONTEXT_MS,
) -> WindowPlan:
    """One deterministic window: stable id, clipped context, exact last core."""
    start = index * core_ms
    end = min(start + core_ms, duration_ms)
    context_start = max(start - context_ms, 0)
    context_end = min(end + context_ms, duration_ms)
    digest = hashlib.sha256(
        f"{source_sha256}:{revision}:{stage}:{start}:{end}".encode("utf-8")
    ).hexdigest()
    return WindowPlan(
        window_id=window_id_for(analysis_id, index),
        window_index=index,
        core_start_ms=start,
        core_end_ms=end,
        context_start_ms=context_start,
        context_end_ms=context_end,
        input_digest=digest,
    )


def build_coverage_plan(
    *,
    analysis_id: uuid.UUID,
    duration_ms: int,
    source_sha256: str,
    revision: int,
    stage: str,
    page_size: int = WINDOW_PAGE_SIZE,
) -> CoveragePlan:
    """The durable descriptor stored on the analysis row."""
    return CoveragePlan(
        analysis_id=analysis_id,
        duration_ms=duration_ms,
        source_sha256=source_sha256,
        revision=revision,
        stage=stage,
        core_ms=CORE_MS,
        context_ms=CONTEXT_MS,
        windows_total=windows_total(duration_ms),
        page_size=max(1, min(int(page_size), MAX_PAGE)),
    )


def coverage_plan_of(
    *,
    analysis_id: uuid.UUID,
    duration_ms: int,
    source_sha256: str,
    revision: int,
    stage: str,
    stored: Mapping[str, Any] | None = None,
) -> CoveragePlan:
    """Read the stored descriptor; an older row without one derives the defaults."""
    data: Mapping[str, Any] = stored if isinstance(stored, Mapping) else {}
    core_ms = int(data.get("core_ms") or CORE_MS)
    context_ms = int(data.get("context_ms") or CONTEXT_MS)
    return CoveragePlan(
        analysis_id=analysis_id,
        duration_ms=duration_ms,
        source_sha256=str(data.get("source_sha256") or source_sha256),
        revision=int(data.get("revision") or revision),
        stage=str(data.get("stage") or stage),
        core_ms=core_ms,
        context_ms=context_ms,
        windows_total=windows_total(duration_ms, core_ms=core_ms),
        page_size=max(1, min(int(data.get("page_size") or WINDOW_PAGE_SIZE), MAX_PAGE)),
    )


def plan_page(
    duration_ms: int,
    *,
    analysis_id: uuid.UUID,
    source_sha256: str,
    revision: int,
    stage: str,
    after: int = -1,
    limit: int = WINDOW_PAGE_SIZE,
) -> list[WindowPlan]:
    """At most ``limit`` (never more than MAX_PAGE) derived windows after a cursor."""
    plan = build_coverage_plan(
        analysis_id=analysis_id,
        duration_ms=duration_ms,
        source_sha256=source_sha256,
        revision=revision,
        stage=stage,
    )
    return plan.page(after=after, limit=limit)


def plan_windows(
    duration_ms: int, *, analysis_id: uuid.UUID, source_sha256: str, revision: int, stage: str
) -> list[WindowPlan]:
    """Every window of a short source; long sources are read through plan_page.

    This is the unpaged helper used by unit tests and by short fixtures. The
    request path never calls it: it materialises one page at a time.
    """
    plan = build_coverage_plan(
        analysis_id=analysis_id,
        duration_ms=duration_ms,
        source_sha256=source_sha256,
        revision=revision,
        stage=stage,
    )
    return [plan.window(index) for index in range(plan.windows_total)]


def probe_duration_ms(probe: Mapping[str, Any] | None) -> int | None:
    """Read the measured duration; never estimate it from bytes or elapsed time."""
    if not probe or not probe.get("available"):
        return None
    seconds = probe.get("duration_seconds")
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return None
    return int(round(float(seconds) * 1000))


def _questions(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 10:
        raise AnalysisError(422, "invalid_questions", "Send at most ten questions.")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or len(item) > 300:
            raise AnalysisError(422, "invalid_questions", "Each question must be short non-empty text.")
        result.append(item.strip())
    return result


async def _window_rows(
    connection: AsyncConnection,
    analysis_id: uuid.UUID,
    *,
    after: int = -1,
    limit: int = WINDOW_PAGE_SIZE,
) -> list[WindowPlan]:
    """One page of materialised windows, ordered by the stable window index."""
    rows = await _all(
        connection,
        """
        SELECT id, window_index, core_start_ms, core_end_ms, context_start_ms, context_end_ms, input_digest
        FROM app.analysis_windows
        WHERE analysis_id = %s AND window_index > %s
        ORDER BY window_index
        LIMIT %s
        """,
        (analysis_id, int(after), max(1, min(int(limit), MAX_PAGE))),
    )
    return [WindowPlan(*row) for row in rows]


async def _admission_limits(settings: Any) -> tuple[int, int]:
    return (
        int(getattr(settings, "analysis_max_waiting_per_workspace", DEFAULT_WAITING_PER_WORKSPACE)),
        int(getattr(settings, "analysis_max_waiting_host", DEFAULT_WAITING_HOST)),
    )


async def admit(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    settings: Any = None,
) -> Admission:
    """Charge one waiting slot atomically, or report why none is available.

    The decision is made for the whole host inside the database under one
    advisory lock, so two racing requests cannot both take the last slot. The
    same request is recognised before a slot is charged. Only the caller's own
    waiting count and queue position come back.
    """
    per_workspace, host = await _admission_limits(settings)
    row = await _one(
        connection,
        "SELECT result, own_waiting, queue_position, retry_after_seconds FROM app.admit_analysis(%s, %s, %s, %s)",
        (workspace_id, analysis_id, per_workspace, host),
    )
    if row is None:
        raise AnalysisError(500, "unexpected", "The admission decision could not be read.")
    return Admission(
        result=str(row[0]),
        own_waiting=int(row[1]),
        queue_position=None if row[2] is None else int(row[2]),
        retry_after_seconds=int(row[3]),
    )


async def release_admission(
    connection: AsyncConnection, *, workspace_id: uuid.UUID, analysis_id: uuid.UUID
) -> bool:
    """Free one waiting slot. True only the first time for a terminal job."""
    row = await _one(
        connection,
        "SELECT app.release_analysis_admission(%s, %s)",
        (workspace_id, analysis_id),
    )
    return bool(row[0]) if row is not None else False


async def _mark_admission_running(
    connection: AsyncConnection, *, workspace_id: uuid.UUID, analysis_id: uuid.UUID
) -> None:
    """Record that the waiting slot became real work; never charges a second slot."""
    await connection.execute(
        """
        UPDATE app.analysis_admissions
        SET state = 'running', started_at = coalesce(started_at, now())
        WHERE workspace_id = %s AND analysis_id = %s AND state = 'waiting'
        """,
        (workspace_id, analysis_id),
    )


async def _workspace_waiting(connection: AsyncConnection, workspace_id: uuid.UUID) -> int:
    row = await _one(
        connection,
        "SELECT count(*) FROM app.analysis_admissions WHERE workspace_id = %s AND state = 'waiting'",
        (workspace_id,),
    )
    return int(row[0]) if row is not None else 0


async def ensure_window_page(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    after: int = -1,
    limit: int = WINDOW_PAGE_SIZE,
) -> WindowPage:
    """Materialise and return one bounded page of the durable coverage plan.

    Rows are keyed by (analysis_id, window_index) and their ids and digests are
    derived from the stored descriptor, so two callers that insert the same page
    collide instead of duplicating it and a worker that resumes at the same
    cursor derives the same references. Only identifiers, indexes and digests
    leave this function.
    """
    row = await _one(
        connection,
        """
        SELECT duration_ms, source_sha256, revision, stage, coverage_plan, plan_cursor
        FROM app.analyses WHERE workspace_id = %s AND id = %s
        """,
        (workspace_id, analysis_id),
    )
    if row is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    plan = coverage_plan_of(
        analysis_id=analysis_id,
        duration_ms=int(row[0]),
        source_sha256=str(row[1]),
        revision=int(row[2]),
        stage=str(row[3]),
        stored=row[4],
    )
    bounded = max(1, min(int(limit), MAX_PAGE))
    first = max(0, int(after) + 1)
    last = min(plan.windows_total, first + bounded)
    cursor = int(row[5])
    if last > cursor:
        target = min(last, cursor + bounded)
        plans = [plan.window(index) for index in range(cursor, target)]
        await _executemany(
            connection,
            """
            INSERT INTO app.analysis_windows
              (id, workspace_id, analysis_id, window_index, core_start_ms, core_end_ms,
               context_start_ms, context_end_ms, input_digest)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (analysis_id, window_index) DO NOTHING
            """,
            [
                (
                    item.window_id,
                    workspace_id,
                    analysis_id,
                    item.window_index,
                    item.core_start_ms,
                    item.core_end_ms,
                    item.context_start_ms,
                    item.context_end_ms,
                    item.input_digest,
                )
                for item in plans
            ],
        )
        await connection.execute(
            """
            UPDATE app.analyses
            SET plan_cursor = greatest(plan_cursor, %s), updated_at = now()
            WHERE workspace_id = %s AND id = %s AND plan_cursor < %s
            """,
            (target, workspace_id, analysis_id, target),
        )
    rows = await _all(
        connection,
        """
        SELECT id, window_index, input_digest FROM app.analysis_windows
        WHERE workspace_id = %s AND analysis_id = %s AND window_index > %s
        ORDER BY window_index
        LIMIT %s
        """,
        (workspace_id, analysis_id, int(after), bounded),
    )
    windows = [
        {"window_id": str(item[0]), "window_index": int(item[1]), "input_digest": str(item[2])}
        for item in rows
    ]
    done = first + len(windows) >= plan.windows_total
    next_cursor = None if done or not windows else int(windows[-1]["window_index"])
    return WindowPage(
        analysis_id=analysis_id,
        after=int(after),
        next_cursor=next_cursor,
        windows_total=plan.windows_total,
        done=done,
        windows=windows,
    )


def _empty_progress(windows_total: int, duration_ms: int) -> dict[str, Any]:
    return {
        "windows_total": windows_total,
        "succeeded": 0,
        "failed": 0,
        "unavailable": 0,
        "pending": windows_total,
        "expected_ms": duration_ms,
        "observed_ms": 0,
    }


async def create_analysis(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    *,
    asset_id: uuid.UUID,
    revision: int = 1,
    stage: str = "observation",
    questions: Sequence[str] | None = None,
    settings: Any = None,
) -> AnalysisView:
    """Resolve the deterministic job, then enqueue it once with its windows."""
    role = await _role(connection, workspace_id, user_id)
    if role is None:
        raise media.MediaError(404, "not_found", "Recording not found.")
    if role not in BUILDER_ROLES:
        raise media.MediaError(403, "insufficient_role", "Only a builder or above may analyse a recording.")
    if stage != "observation":
        raise AnalysisError(422, "unsupported_stage", "Only the observation stage exists in this build.")
    if revision < 1:
        raise AnalysisError(422, "invalid_revision", "Revision must be at least one.")
    asset = await sources._verified_asset(connection, workspace_id, asset_id)
    consent = await _one(
        connection,
        """
        SELECT revision, state FROM app.consent_grants
        WHERE workspace_id = %s AND asset_id = %s AND purpose = 'analysis'
        """,
        (workspace_id, asset_id),
    )
    if consent is None or consent[1] != "active":
        raise media.MediaError(403, "consent_required", "Grant analysis consent before starting a job.")
    probe = await _one(
        connection,
        """
        SELECT probe FROM app.recording_epochs
        WHERE workspace_id = %s AND asset_id = %s ORDER BY epoch DESC LIMIT 1
        """,
        (workspace_id, asset_id),
    )
    duration_ms = probe_duration_ms(probe[0] if probe is not None else None)
    if duration_ms is None and settings is not None:
        # No stored probe: measure the verified source with the local decoder.
        ffmpeg = decoder.resolve_ffmpeg(settings)
        if ffmpeg is not None:
            source_path = (
                media.asset_directory(settings, asset[4]) / f"epoch-{int(asset[7])}" / "source.bin"
            )
            try:
                measured = await asyncio.to_thread(decoder.probe_media, ffmpeg, source_path)
            except Exception:  # noqa: BLE001 - an unreadable file keeps the typed refusal below
                measured = None
            if measured is not None and measured.duration_ms > 0:
                duration_ms = measured.duration_ms
    if duration_ms is None:
        raise media.MediaError(
            409, "duration_unavailable", "The source has no measured duration; probe it before analysing."
        )
    generation = int(asset[2])
    source_sha256 = str(asset[5])
    analysis_id = analysis_id_for(workspace_id, asset_id, generation, revision, stage)
    plan = build_coverage_plan(
        analysis_id=analysis_id,
        duration_ms=duration_ms,
        source_sha256=source_sha256,
        revision=revision,
        stage=stage,
        page_size=int(getattr(settings, "analysis_window_page_size", WINDOW_PAGE_SIZE)),
    )
    inserted = await _one(
        connection,
        """
        INSERT INTO app.analyses
          (id, workspace_id, asset_id, created_by, asset_generation, revision, stage,
           source_sha256, duration_ms, consent_revision, questions, progress, coverage_plan)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (workspace_id, asset_id, revision, stage) DO NOTHING
        RETURNING id
        """,
        (
            analysis_id,
            workspace_id,
            asset_id,
            user_id,
            generation,
            revision,
            stage,
            source_sha256,
            duration_ms,
            int(consent[0]),
            Jsonb(_questions(list(questions) if questions is not None else None)),
            Jsonb(_empty_progress(plan.windows_total, duration_ms)),
            Jsonb(plan.as_json()),
        ),
    )
    if inserted is not None:
        # One transaction: the waiting slot is charged once, then only the first
        # page of the durable plan is materialised. A capacity refusal rolls the
        # whole request back, so no job, slot or window row is left behind.
        admission = await admit(
            connection, workspace_id=workspace_id, analysis_id=analysis_id, settings=settings
        )
        if not admission.admitted:
            raise AnalysisCapacityError(
                admission.result,
                retry_after_seconds=admission.retry_after_seconds or RETRY_AFTER_SECONDS,
                own_waiting=admission.own_waiting,
            )
        await ensure_window_page(
            connection,
            workspace_id=workspace_id,
            analysis_id=analysis_id,
            after=-1,
            limit=plan.page_size,
        )
        event = await _one(
            connection,
            """
            INSERT INTO app.events (workspace_id, aggregate_type, aggregate_id, aggregate_sequence, data)
            VALUES (%s, 'analysis', %s, 1, %s) RETURNING id
            """,
            (
                workspace_id,
                analysis_id,
                Jsonb(
                    {
                        "analysis_id": str(analysis_id),
                        "asset_id": str(asset_id),
                        "generation": generation,
                        "revision": revision,
                        "stage": stage,
                        "windows": plan.windows_total,
                    }
                ),
            ),
        )
        if event is not None:
            await connection.execute(
                """
                INSERT INTO app.outbox (workspace_id, event_id, destination, payload)
                VALUES (%s, %s, 'analysis', %s)
                ON CONFLICT (workspace_id, event_id, destination) DO NOTHING
                """,
                (
                    workspace_id,
                    event[0],
                    Jsonb({"analysis_id": str(analysis_id), "revision": revision, "stage": stage}),
                ),
            )
    return await read_analysis(connection, user_id, workspace_id, analysis_id, created=inserted is not None)


async def read_analysis(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    *,
    created: bool = False,
) -> AnalysisView:
    if await _role(connection, workspace_id, user_id) is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    row = await _one(
        connection,
        """
        SELECT id, asset_id, asset_generation, revision, stage, state, error_code, duration_ms,
               consent_revision, questions, progress, result_links
        FROM app.analyses WHERE workspace_id = %s AND id = %s
        """,
        (workspace_id, analysis_id),
    )
    if row is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    live = await _one(
        connection,
        """
        SELECT 1 FROM app.assets s
        WHERE s.workspace_id = %s AND s.id = %s AND s.state = 'verified'
          AND s.generation = %s
          AND (s.deletion_deadline IS NULL OR s.deletion_deadline > now())
        """,
        (workspace_id, row[1], int(row[2])),
    )
    if live is None:
        raise media.MediaError(409, "asset_deleted", "This recording was discarded.")
    return AnalysisView(
        analysis_id=row[0],
        asset_id=row[1],
        asset_generation=int(row[2]),
        revision=int(row[3]),
        stage=str(row[4]),
        state=str(row[5]),
        error_code=row[6],
        duration_ms=int(row[7]),
        consent_revision=int(row[8]),
        questions=list(row[9] or []),
        progress=dict(row[10] or {}),
        result_links=dict(row[11] or {}),
        windows=await _window_rows(connection, analysis_id),
        created=created,
    )


async def coverage(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    *,
    after: int | None = None,
    limit: int = DEFAULT_PAGE,
) -> CoveragePage:
    """Paged expected/observed ranges, gaps, failures and the checkpoint per window."""
    if await _role(connection, workspace_id, user_id) is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    analysis = await _one(
        connection,
        "SELECT state, progress FROM app.analyses WHERE workspace_id = %s AND id = %s",
        (workspace_id, analysis_id),
    )
    if analysis is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    bounded = max(1, min(int(limit), MAX_PAGE))
    rows = await _all(
        connection,
        """
        SELECT w.id, w.window_index, w.core_start_ms, w.core_end_ms, w.context_start_ms, w.context_end_ms,
               w.status, w.attempt, w.heartbeat_at, w.error_code, w.result_ref, w.coverage_observed_ms,
               c.stage, c.status, c.recorded_at
        FROM app.analysis_windows w
        LEFT JOIN LATERAL (
          SELECT stage, status, recorded_at FROM app.analysis_checkpoints c
          WHERE c.window_id = w.id ORDER BY recorded_at DESC LIMIT 1
        ) c ON TRUE
        WHERE w.analysis_id = %s AND w.window_index > %s
        ORDER BY w.window_index
        LIMIT %s
        """,
        (analysis_id, -1 if after is None else int(after), bounded + 1),
    )
    page = rows[:bounded]
    next_cursor = int(page[-1][1]) if len(rows) > bounded and page else None
    windows: list[dict[str, Any]] = []
    expected: list[dict[str, int]] = []
    observed: list[dict[str, int]] = []
    gaps: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for row in page:
        index = int(row[1])
        core_start, core_end = int(row[2]), int(row[3])
        expected.append({"start_ms": core_start, "end_ms": core_end})
        status = str(row[6])
        covered = int(row[11])
        if covered > 0:
            observed.append({"start_ms": core_start, "end_ms": core_start + covered})
        if status != "succeeded":
            gaps.append(
                {
                    "window_index": index,
                    "start_ms": core_start,
                    "end_ms": core_end,
                    "status": status,
                }
            )
        if status in {"failed", "unavailable"}:
            failures.append(
                {
                    "window_index": index,
                    "status": status,
                    "error_code": row[9],
                    "attempt": int(row[7]),
                }
            )
        windows.append(
            {
                "window_id": row[0],
                "window_index": index,
                "core_start_ms": core_start,
                "core_end_ms": core_end,
                "context_start_ms": int(row[4]),
                "context_end_ms": int(row[5]),
                "status": status,
                "attempt": int(row[7]),
                "heartbeat_at": row[8],
                "error_code": row[9],
                "result_ref": row[10],
                "coverage_observed_ms": covered,
                "checkpoint": None
                if row[12] is None
                else {"stage": row[12], "status": row[13], "recorded_at": row[14]},
                "retry_path": None
                if status == "succeeded"
                else f"/api/v1/workspaces/{workspace_id}/analyses/{analysis_id}/windows/{row[0]}/retry",
            }
        )
    return CoveragePage(
        analysis_id=analysis_id,
        state=str(analysis[0]),
        progress=dict(analysis[1] or {}),
        windows=windows,
        expected_ranges=expected,
        observed_ranges=observed,
        gaps=gaps,
        failures=failures,
        next_cursor=next_cursor,
    )


async def retry_window(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    window_id: uuid.UUID,
    *,
    settings: Any = None,
) -> RetryResult:
    """Queue one scoped retry; never rewrites a completed window or a live lease.

    A retry is fenced: it takes a new attempt and a new fence, so a worker that
    was still holding the old attempt can no longer renew, checkpoint, write a
    result or promote. A window with a live lease is refused instead of stolen.
    """
    role = await _role(connection, workspace_id, user_id)
    if role is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    if role not in BUILDER_ROLES:
        raise media.MediaError(403, "insufficient_role", "Only a builder or above may retry a window.")
    window = await _one(
        connection,
        """
        SELECT w.status, w.attempt, (w.lease_until IS NOT NULL AND w.lease_until > now())
        FROM app.analysis_windows w
        JOIN app.analyses a ON a.id = w.analysis_id AND a.workspace_id = w.workspace_id
        WHERE w.workspace_id = %s AND w.analysis_id = %s AND w.id = %s
        """,
        (workspace_id, analysis_id, window_id),
    )
    if window is None:
        raise media.MediaError(404, "not_found", "Window not found.")
    if window[0] == "succeeded":
        raise media.MediaError(409, "window_complete", "That window already completed; a retry writes nothing.")
    if bool(window[2]):
        raise media.MediaError(
            409,
            "window_leased",
            "That window is held by a live worker lease; retry after it expires.",
        )
    attempt = int(window[1]) + 1
    updated = await _one(
        connection,
        """
        UPDATE app.analysis_windows
        SET status = 'pending', attempt = %s, error_code = NULL, result_ref = NULL,
            coverage_observed_ms = 0, heartbeat_at = NULL, lease_owner = NULL, lease_until = NULL,
            fence = fence + 1, attempt_identity = gen_random_uuid()
        WHERE workspace_id = %s AND analysis_id = %s AND id = %s AND status <> 'succeeded'
          AND (lease_until IS NULL OR lease_until < now())
        RETURNING id
        """,
        (attempt, workspace_id, analysis_id, window_id),
    )
    if updated is None:
        raise media.MediaError(
            409,
            "window_leased",
            "That window is held by a live worker lease; retry after it expires.",
        )
    event = await _one(
        connection,
        """
        INSERT INTO app.events (workspace_id, aggregate_type, aggregate_id, aggregate_sequence, data)
        VALUES (%s, 'analysis_window', %s, %s, %s) RETURNING id
        """,
        (
            workspace_id,
            window_id,
            attempt,
            Jsonb({"analysis_id": str(analysis_id), "window_id": str(window_id), "attempt": attempt}),
        ),
    )
    job = await _one(
        connection,
        """
        INSERT INTO app.outbox (workspace_id, event_id, destination, payload)
        VALUES (%s, %s, 'analysis-retry', %s)
        RETURNING id
        """,
        (
            workspace_id,
            event[0],
            Jsonb(
                {
                    "analysis_id": str(analysis_id),
                    "window_id": str(window_id),
                    "attempt": attempt,
                }
            ),
        ),
    )
    await connection.execute(
        "UPDATE app.analyses SET state = 'queued', error_code = NULL, updated_at = now() WHERE id = %s",
        (analysis_id,),
    )
    # A retired job that becomes active again needs its waiting slot back; the
    # same admission call refuses it when the queue is full and charges nothing.
    admission = await admit(
        connection, workspace_id=workspace_id, analysis_id=analysis_id, settings=settings
    )
    if not admission.admitted:
        raise AnalysisCapacityError(
            admission.result,
            retry_after_seconds=admission.retry_after_seconds or RETRY_AFTER_SECONDS,
            own_waiting=admission.own_waiting,
        )
    return RetryResult(analysis_id, window_id, job[0], attempt, "queued")


def _result_reference(window_id: uuid.UUID, attempt: int) -> str:
    return f"analysis-window:{window_id}:attempt:{attempt}"


_CHECKPOINT_ORDER = {"started": 1, "completed": 2, "failed": 2, "unavailable": 2}


async def _promotable(connection: AsyncConnection, workspace_id: uuid.UUID, analysis_id: uuid.UUID) -> bool:
    """A discarded, expired, superseded or unconsented source can never be promoted."""
    row = await _one(
        connection,
        """
        SELECT 1
        FROM app.analyses a
        JOIN app.assets s ON s.id = a.asset_id AND s.workspace_id = a.workspace_id
        JOIN app.preview_approvals p
          ON p.asset_id = a.asset_id AND p.workspace_id = a.workspace_id AND p.state = 'active'
        JOIN app.consent_grants c
          ON c.asset_id = a.asset_id AND c.workspace_id = a.workspace_id
         AND c.purpose = 'analysis' AND c.state = 'active'
        WHERE a.workspace_id = %s AND a.id = %s
          AND s.state = 'verified' AND s.generation = a.asset_generation
          AND (s.deletion_deadline IS NULL OR s.deletion_deadline > now())
        """,
        (workspace_id, analysis_id),
    )
    return row is not None


async def record_checkpoint(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    window_id: uuid.UUID,
    attempt: int,
    stage: str,
    status: str,
    result_ref: str | None = None,
    detail: Mapping[str, Any] | None = None,
    fence: int | None = None,
) -> bool:
    """One row per attempt and stage; a replayed activity inserts nothing.

    With a fence the insert only lands while that fence still owns the window,
    so a superseded attempt writes no checkpoint at all.
    """
    if not await _promotable(connection, workspace_id, analysis_id):
        return False
    inserted = await _one(
        connection,
        """
        INSERT INTO app.analysis_checkpoints
          (workspace_id, analysis_id, window_id, sequence, stage, status, attempt, result_ref, detail)
        SELECT %s, %s, %s, %s, %s, %s, %s, %s, %s
        WHERE %s::bigint IS NULL OR EXISTS (
          SELECT 1 FROM app.analysis_windows w
          WHERE w.workspace_id = %s AND w.id = %s AND w.fence = %s AND w.attempt = %s
        )
        ON CONFLICT (window_id, attempt, stage) DO NOTHING
        RETURNING id
        """,
        (
            workspace_id,
            analysis_id,
            window_id,
            attempt * 10 + _CHECKPOINT_ORDER.get(stage, 9),
            stage,
            status,
            attempt,
            result_ref,
            Jsonb(dict(detail or {})),
            fence,
            workspace_id,
            window_id,
            fence if fence is not None else -1,
            attempt,
        ),
    )
    return inserted is not None


async def _promote_result(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    window_id: uuid.UUID,
    fence: int,
    reference: str,
) -> bool:
    """Merge one result reference back onto the analysis, fenced to its claim."""
    row = await _one(
        connection,
        """
        UPDATE app.analyses
        SET result_links = result_links || %s::jsonb, updated_at = now()
        WHERE workspace_id = %s AND id = %s
          AND EXISTS (
            SELECT 1 FROM app.analysis_windows w
            WHERE w.workspace_id = %s AND w.id = %s AND w.fence = %s AND w.status = 'succeeded'
          )
        RETURNING id
        """,
        (Jsonb({str(window_id): reference}), workspace_id, analysis_id, workspace_id, window_id, fence),
    )
    return row is not None


async def _finish_window(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    window_id: uuid.UUID,
    fence: int,
    status: str,
    error_code: str | None,
    coverage_ms: int,
    result_ref: str | None = None,
) -> bool:
    """Close the attempt that still holds the fence; a stale finish changes nothing."""
    row = await _one(
        connection,
        """
        UPDATE app.analysis_windows
        SET status = %s, error_code = %s, coverage_observed_ms = %s, result_ref = %s,
            heartbeat_at = now(), lease_owner = NULL, lease_until = NULL
        WHERE workspace_id = %s AND id = %s AND fence = %s AND status = 'running'
        RETURNING id
        """,
        (status, error_code, coverage_ms, result_ref, workspace_id, window_id, fence),
    )
    return row is not None


async def refresh_progress(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    window_id: uuid.UUID | None = None,
    fence: int | None = None,
) -> str:
    """Recompute the snapshot from stored windows; never report planned as done.

    The total comes from the durable coverage plan, so windows that are not
    materialised yet still count as pending. With a window and fence the caller
    only promotes while that claim is still the owner, so a superseded attempt
    can neither rewrite the snapshot nor free capacity. A terminal state frees
    the waiting slot exactly once.
    """
    current = await _one(
        connection,
        """
        SELECT state, duration_ms, coverage_plan FROM app.analyses
        WHERE workspace_id = %s AND id = %s
        """,
        (workspace_id, analysis_id),
    )
    if current is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    if not await _promotable(connection, workspace_id, analysis_id):
        # A stale worker can finish its own loop, but it can never promote a
        # discarded, expired, superseded or unconsented source.
        return str(current[0])
    if window_id is not None and fence is not None:
        held = await _one(
            connection,
            "SELECT 1 FROM app.analysis_windows WHERE workspace_id = %s AND id = %s AND fence = %s",
            (workspace_id, window_id, fence),
        )
        if held is None:
            return str(current[0])
    plan = coverage_plan_of(
        analysis_id=analysis_id,
        duration_ms=int(current[1]),
        source_sha256="",
        revision=1,
        stage="observation",
        stored=current[2],
    )
    total = plan.windows_total
    row = await _one(
        connection,
        """
        SELECT count(*) FILTER (WHERE status = 'succeeded'),
               count(*) FILTER (WHERE status = 'failed'),
               count(*) FILTER (WHERE status = 'unavailable'),
               coalesce(sum(core_end_ms - core_start_ms) FILTER (WHERE status = 'succeeded'), 0)
        FROM app.analysis_windows WHERE workspace_id = %s AND analysis_id = %s
        """,
        (workspace_id, analysis_id),
    )
    if row is None:  # pragma: no cover - aggregate always returns a row
        raise AnalysisError(500, "unexpected", "The analysis snapshot could not be computed.")
    succeeded, failed, unavailable, observed_ms = (int(value) for value in row)
    pending = max(0, total - succeeded - failed - unavailable)
    if unavailable > 0:
        state, error_code = "unavailable", "observation_unavailable"
    elif pending > 0:
        state = "running" if succeeded + failed + unavailable > 0 else "queued"
        error_code = None
    elif failed == total and total > 0:
        state, error_code = "failed", "observation_failed"
    elif failed > 0:
        state, error_code = "partial", "observation_failed"
    else:
        state, error_code = "completed", None
    progress = {
        "windows_total": total,
        "succeeded": succeeded,
        "failed": failed,
        "unavailable": unavailable,
        "pending": pending,
        "expected_ms": plan.duration_ms,
        "observed_ms": observed_ms,
        "waiting": await _workspace_waiting(connection, workspace_id),
    }
    await connection.execute(
        """
        UPDATE app.analyses
        SET state = %s, error_code = %s, progress = %s, version = version + 1, updated_at = now()
        WHERE workspace_id = %s AND id = %s
        """,
        (state, error_code, Jsonb(progress), workspace_id, analysis_id),
    )
    if state in TERMINAL_STATES:
        # Terminal capacity is freed once: a second refresh writes nothing.
        await release_admission(connection, workspace_id=workspace_id, analysis_id=analysis_id)
    if state == "completed":
        # Seven days after a completed analysis, or the earlier submission deadline.
        await connection.execute(
            """
            UPDATE app.assets s
            SET deletion_deadline = LEAST(
                    coalesce(s.deletion_deadline, now() + interval '7 days'),
                    now() + interval '7 days'
                ),
                updated_at = now(),
                version = s.version + 1
            FROM app.analyses a
            WHERE a.workspace_id = %s AND a.id = %s
              AND s.id = a.asset_id AND s.workspace_id = a.workspace_id
            """,
            (workspace_id, analysis_id),
        )
    return state


async def claim_window(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    window_id: uuid.UUID,
    worker_id: str,
    lease_seconds: int = LEASE_SECONDS,
) -> WindowClaim | None:
    """Claim available or expired work with a new attempt identity and a fence.

    Availability and the new lease are both evaluated on database time, so two
    workers racing for one window produce exactly one owner and the loser gets
    no row. Taking over an expired running attempt is a new logical attempt:
    the previous attempt's verified checkpoints stay and every write from the
    old attempt becomes stale.
    """
    row = await _one(
        connection,
        """
        UPDATE app.analysis_windows
        SET status = 'running',
            attempt = CASE WHEN status = 'running' THEN attempt + 1 ELSE attempt END,
            heartbeat_at = now(),
            lease_owner = %s,
            lease_until = now() + make_interval(secs => %s),
            fence = fence + 1,
            attempt_identity = gen_random_uuid()
        WHERE workspace_id = %s AND analysis_id = %s AND id = %s
          AND status <> 'succeeded'
          AND (lease_until IS NULL OR lease_until < now())
        RETURNING id, window_index, core_start_ms, core_end_ms, context_start_ms, context_end_ms,
                  input_digest, attempt, fence, attempt_identity, lease_owner
        """,
        (worker_id, max(1, int(lease_seconds)), workspace_id, analysis_id, window_id),
    )
    if row is None:
        return None
    return WindowClaim(
        window_id=row[0],
        window_index=int(row[1]),
        core_start_ms=int(row[2]),
        core_end_ms=int(row[3]),
        context_start_ms=int(row[4]),
        context_end_ms=int(row[5]),
        input_digest=str(row[6]),
        attempt=int(row[7]),
        fence=int(row[8]),
        attempt_identity=row[9],
        lease_owner=str(row[10]),
    )


async def renew_lease(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    window_id: uuid.UUID,
    fence: int,
    worker_id: str,
    lease_seconds: int = LEASE_SECONDS,
) -> bool:
    """Extend a lease the caller still holds; a superseded fence renews nothing."""
    row = await _one(
        connection,
        """
        UPDATE app.analysis_windows
        SET lease_until = now() + make_interval(secs => %s), heartbeat_at = now()
        WHERE workspace_id = %s AND id = %s AND fence = %s AND lease_owner = %s
          AND status = 'running' AND lease_until > now()
        RETURNING lease_until
        """,
        (max(1, int(lease_seconds)), workspace_id, window_id, int(fence), worker_id),
    )
    return row is not None


async def reap_expired_leases(
    connection: AsyncConnection, *, workspace_id: uuid.UUID, limit: int = DEFAULT_PAGE
) -> int:
    """Mark expired running attempts reclaimable in one bounded page.

    Fence and attempt move forward, so the abandoned worker can no longer
    renew, checkpoint, finish or promote. Its verified checkpoints stay.
    """
    bounded = max(1, min(int(limit), MAX_PAGE))
    rows = await _all(
        connection,
        """
        UPDATE app.analysis_windows w
        SET status = 'pending',
            attempt = w.attempt + 1,
            fence = w.fence + 1,
            attempt_identity = gen_random_uuid(),
            lease_owner = NULL,
            lease_until = NULL,
            heartbeat_at = NULL,
            error_code = 'lease_expired'
        WHERE w.id IN (
          SELECT id FROM app.analysis_windows
          WHERE workspace_id = %s AND status = 'running'
            AND lease_until IS NOT NULL AND lease_until < now()
          ORDER BY lease_until
          LIMIT %s
          FOR UPDATE SKIP LOCKED
        )
        RETURNING w.id
        """,
        (workspace_id, bounded),
    )
    return len(rows)


async def workspaces_with_expired_leases(
    connection: AsyncConnection, limit: int = 50
) -> list[uuid.UUID]:
    """Workspace identifiers only: the dispatcher never reads another tenant's rows."""
    rows = await _all(
        connection,
        "SELECT app.workspaces_with_expired_leases(%s)",
        (max(1, min(int(limit), 200)),),
    )
    return [row[0] for row in rows]


async def window_state(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    window_id: uuid.UUID,
) -> dict[str, Any] | None:
    """The stored outcome of one window, used when a claim finds no work."""
    row = await _one(
        connection,
        """
        SELECT window_index, status, coverage_observed_ms, error_code, result_ref
        FROM app.analysis_windows
        WHERE workspace_id = %s AND analysis_id = %s AND id = %s
        """,
        (workspace_id, analysis_id, window_id),
    )
    if row is None:
        return None
    return {
        "window_index": int(row[0]),
        "status": str(row[1]),
        "coverage_ms": int(row[2]),
        "error_code": row[3],
        "result_ref": row[4],
    }


async def run_claimed(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    claim: WindowClaim,
    adapter: ObservationAdapter,
    worker_id: str,
    renew: Callable[[], Awaitable[bool]] | None = None,
) -> WindowRun:
    """Checkpoint, observe and finish one fenced claim.

    ``renew`` is an optional background heartbeat that keeps the lease alive
    while the adapter works and reports False as soon as the fence is lost.
    """
    if not await _promotable(connection, workspace_id, analysis_id):
        raise AnalysisError(409, "source_revoked", "The recording is no longer available for analysis.")
    await _mark_admission_running(connection, workspace_id=workspace_id, analysis_id=analysis_id)
    plan = claim.plan()
    await record_checkpoint(
        connection,
        workspace_id=workspace_id,
        analysis_id=analysis_id,
        window_id=claim.window_id,
        attempt=claim.attempt,
        stage="started",
        status="ok",
        detail={
            "worker": worker_id,
            "adapter": getattr(adapter, "name", "unknown"),
            "fence": claim.fence,
            "attempt_identity": str(claim.attempt_identity),
        },
        fence=claim.fence,
    )
    heartbeat = renew or (
        lambda: renew_lease(
            connection,
            workspace_id=workspace_id,
            window_id=claim.window_id,
            fence=claim.fence,
            worker_id=worker_id,
        )
    )
    try:
        observe_with = getattr(adapter, "observe_with", None)
        if observe_with is not None:
            result = await observe_with(connection, plan, analysis_id)
        else:
            result = await adapter.observe(plan, analysis_id=analysis_id)
    except ObservationUnavailable as exc:
        logger.warning(
            "analysis_window_unavailable",
            extra={
                "event": "analysis_window_unavailable",
                "code": exc.code,
                "window_id": str(claim.window_id),
            },
        )
        await record_checkpoint(
            connection,
            workspace_id=workspace_id,
            analysis_id=analysis_id,
            window_id=claim.window_id,
            attempt=claim.attempt,
            stage="unavailable",
            status="terminal",
            detail={"code": exc.code, "adapter": getattr(adapter, "name", "unknown")},
            fence=claim.fence,
        )
        closed = await _finish_window(
            connection,
            workspace_id=workspace_id,
            window_id=claim.window_id,
            fence=claim.fence,
            status="unavailable",
            error_code=exc.code,
            coverage_ms=0,
        )
        if not closed:
            raise StaleAttempt() from exc
        await refresh_progress(
            connection,
            workspace_id=workspace_id,
            analysis_id=analysis_id,
            window_id=claim.window_id,
            fence=claim.fence,
        )
        return WindowRun(claim.window_id, claim.window_index, "unavailable", 0, exc.code, None, False)
    except Exception as exc:  # noqa: BLE001 - a refused activity is reported, not retried forever
        code = f"{type(exc).__name__}".lower()
        await record_checkpoint(
            connection,
            workspace_id=workspace_id,
            analysis_id=analysis_id,
            window_id=claim.window_id,
            attempt=claim.attempt,
            stage="failed",
            status="retryable",
            detail={"code": code},
            fence=claim.fence,
        )
        closed = await _finish_window(
            connection,
            workspace_id=workspace_id,
            window_id=claim.window_id,
            fence=claim.fence,
            status="failed",
            error_code="observation_failed",
            coverage_ms=0,
        )
        if not closed:
            raise StaleAttempt() from exc
        await refresh_progress(
            connection,
            workspace_id=workspace_id,
            analysis_id=analysis_id,
            window_id=claim.window_id,
            fence=claim.fence,
        )
        return WindowRun(claim.window_id, claim.window_index, "failed", 0, "observation_failed", None, False)
    # The lease is still ours: renew once before the final writes, so a claim
    # that was superseded while the adapter worked can never finish.
    if not await heartbeat():
        raise StaleAttempt("The lease was lost while this window was being observed.")
    reference = _result_reference(claim.window_id, claim.attempt)
    observations = result.get("observations") if isinstance(result, dict) else None
    await record_checkpoint(
        connection,
        workspace_id=workspace_id,
        analysis_id=analysis_id,
        window_id=claim.window_id,
        attempt=claim.attempt,
        stage="completed",
        status="ok",
        result_ref=reference,
        detail={
            "simulated": bool(result.get("simulated")) if isinstance(result, dict) else False,
            "observations": len(observations) if isinstance(observations, list) else 0,
            "fence": claim.fence,
        },
        fence=claim.fence,
    )
    closed = await _finish_window(
        connection,
        workspace_id=workspace_id,
        window_id=claim.window_id,
        fence=claim.fence,
        status="succeeded",
        error_code=None,
        coverage_ms=claim.core_ms,
        result_ref=reference,
    )
    if not closed:
        raise StaleAttempt("This window was finished by a newer attempt.")
    promoted = await _promote_result(
        connection,
        workspace_id=workspace_id,
        analysis_id=analysis_id,
        window_id=claim.window_id,
        fence=claim.fence,
        reference=reference,
    )
    if not promoted:
        raise StaleAttempt("This window's result was superseded before it could be promoted.")
    await refresh_progress(
        connection,
        workspace_id=workspace_id,
        analysis_id=analysis_id,
        window_id=claim.window_id,
        fence=claim.fence,
    )
    return WindowRun(claim.window_id, claim.window_index, "succeeded", claim.core_ms, None, reference, False)


async def run_window(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    window_id: uuid.UUID,
    adapter: ObservationAdapter,
    worker_id: str = "worker",
) -> WindowRun:
    """Claim, checkpoint, observe and finish one window; a replay is idempotent."""
    row = await _one(
        connection,
        """
        SELECT window_index, core_end_ms - core_start_ms, status
        FROM app.analysis_windows
        WHERE workspace_id = %s AND analysis_id = %s AND id = %s
        """,
        (workspace_id, analysis_id, window_id),
    )
    if row is None:
        raise AnalysisError(404, "not_found", "Window not found.")
    if not await _promotable(connection, workspace_id, analysis_id):
        raise AnalysisError(409, "source_revoked", "The recording is no longer available for analysis.")
    index, core_ms = int(row[0]), int(row[1])
    if row[2] == "succeeded":
        return WindowRun(window_id, index, "succeeded", core_ms, None, None, True)
    claim = await claim_window(
        connection,
        workspace_id=workspace_id,
        analysis_id=analysis_id,
        window_id=window_id,
        worker_id=worker_id,
    )
    if claim is None:
        # Another live owner holds the lease; this worker does not steal it.
        return WindowRun(window_id, index, "leased", 0, None, None, True)
    return await run_claimed(
        connection,
        workspace_id=workspace_id,
        analysis_id=analysis_id,
        claim=claim,
        adapter=adapter,
        worker_id=worker_id,
    )


async def run_analysis(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    adapter: ObservationAdapter,
    worker_id: str = "worker",
    max_windows: int | None = None,
    page_size: int = WINDOW_PAGE_SIZE,
) -> RunReport:
    """Run pending windows page by page; stop the whole job on unavailable.

    A window another live owner holds is skipped, never stolen, and a window
    that already succeeded is never attempted twice.
    """
    cursor = -1
    attempted = succeeded = failed = unavailable = 0
    while True:
        page = await ensure_window_page(
            connection,
            workspace_id=workspace_id,
            analysis_id=analysis_id,
            after=cursor,
            limit=page_size,
        )
        rows = await _all(
            connection,
            """
            SELECT id, status FROM app.analysis_windows
            WHERE workspace_id = %s AND analysis_id = %s AND window_index > %s
            ORDER BY window_index
            LIMIT %s
            """,
            (workspace_id, analysis_id, cursor, len(page.windows) or 1),
        )
        stop = False
        for window_id, status in rows:
            if max_windows is not None and attempted >= max_windows:
                break
            if status == "succeeded":
                continue
            try:
                outcome = await run_window(
                    connection,
                    workspace_id=workspace_id,
                    analysis_id=analysis_id,
                    window_id=window_id,
                    adapter=adapter,
                    worker_id=worker_id,
                )
            except StaleAttempt:
                continue
            if outcome.status == "leased":
                continue
            attempted += 1
            if outcome.status == "succeeded":
                succeeded += 1
            elif outcome.status == "unavailable":
                unavailable += 1
            else:
                failed += 1
            if outcome.status == "unavailable":
                stop = True
                break
        if stop or (max_windows is not None and attempted >= max_windows):
            break
        if page.done or page.next_cursor is None:
            break
        cursor = page.next_cursor
    snapshot = await _one(
        connection,
        "SELECT state FROM app.analyses WHERE workspace_id = %s AND id = %s",
        (workspace_id, analysis_id),
    )
    state = str(snapshot[0]) if snapshot is not None else await refresh_progress(
        connection, workspace_id=workspace_id, analysis_id=analysis_id
    )
    return RunReport(analysis_id, state, attempted, succeeded, failed, unavailable)




@dataclass(frozen=True)
class OutboxJob:
    outbox_id: uuid.UUID
    event_id: uuid.UUID
    destination: str
    payload: dict[str, Any]
    attempts: int


async def lease_outbox(
    connection: AsyncConnection, *, workspace_id: uuid.UUID, limit: int = 5
) -> list[OutboxJob]:
    """Claim due rows with SKIP LOCKED so two dispatchers never take one job."""
    rows = await _all(
        connection,
        """
        UPDATE app.outbox o
        SET status = 'claimed', attempts = o.attempts + 1
        WHERE o.id IN (
          SELECT id FROM app.outbox
          WHERE workspace_id = %s AND status = 'pending' AND next_attempt_at <= now()
          ORDER BY created_at
          FOR UPDATE SKIP LOCKED
          LIMIT %s
        )
        RETURNING o.id, o.event_id, o.destination, o.payload, o.attempts
        """,
        (workspace_id, max(1, min(int(limit), 50))),
    )
    return [OutboxJob(row[0], row[1], str(row[2]), dict(row[3] or {}), int(row[4])) for row in rows]


async def mark_outbox_sent(
    connection: AsyncConnection, *, workspace_id: uuid.UUID, job: OutboxJob, reference: str
) -> None:
    """Record delivery and one receipt so a replay is recognisably the same job."""
    await connection.execute(
        "UPDATE app.outbox SET status = 'sent' WHERE workspace_id = %s AND id = %s",
        (workspace_id, job.outbox_id),
    )
    await connection.execute(
        """
        INSERT INTO app.inbox_receipts (workspace_id, consumer, event_id)
        VALUES (%s, 'analysis-dispatcher', %s)
        ON CONFLICT (workspace_id, consumer, event_id) DO NOTHING
        """,
        (workspace_id, job.event_id),
    )


async def release_outbox(
    connection: AsyncConnection, *, workspace_id: uuid.UUID, job: OutboxJob, delay_seconds: int
) -> None:
    await connection.execute(
        """
        UPDATE app.outbox
        SET status = CASE WHEN attempts >= 5 THEN 'failed' ELSE 'pending' END,
            next_attempt_at = now() + make_interval(secs => %s)
        WHERE workspace_id = %s AND id = %s
        """,
        (max(0, int(delay_seconds)), workspace_id, job.outbox_id),
    )


async def dispatch_once(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    starter: Callable[[OutboxJob], Any],
    limit: int = 5,
) -> list[OutboxJob]:
    """Lease, hand to the workflow starter and record the real outcome."""
    jobs = await lease_outbox(connection, workspace_id=workspace_id, limit=limit)
    for job in jobs:
        try:
            reference = await starter(job)
        except Exception:  # noqa: BLE001 - a refused start is retried with backoff
            await release_outbox(
                connection,
                workspace_id=workspace_id,
                job=job,
                delay_seconds=min(2**job.attempts, 60),
            )
        else:
            await mark_outbox_sent(
                connection, workspace_id=workspace_id, job=job, reference=str(reference)
            )
    return jobs


class SimulatedObservationAdapter:
    """An explicit synthetic fixture. Its output is labelled simulated, never a finding."""

    name = "simulated"

    async def observe(self, window: WindowPlan, *, analysis_id: uuid.UUID) -> dict[str, Any]:
        await asyncio.sleep(0)
        return {
            "simulated": True,
            "window_index": window.window_index,
            "digest": window.input_digest,
            "observations": [],
        }


class LocalObservationAdapter:
    """A local command over provisioned weights; no network, no fallback, no invention."""

    name = "local"

    def __init__(
        self,
        *,
        models_root: Path,
        manifest: Mapping[str, Any] | None,
        command: str | None,
    ) -> None:
        self._models_root = models_root
        self._manifest = manifest
        self._command = command

    def _weights(self) -> Path:
        manifest = self._manifest
        if manifest is None:
            raise ObservationUnavailable("weights_missing", "No accepted model manifest is provisioned.")
        name = str(manifest.get("name", ""))
        version = str(manifest.get("version", ""))
        if not name or not version:
            raise ObservationUnavailable("weights_missing", "The model manifest is incomplete.")
        path = self._models_root / f"{name}-{version}.bin"
        if not path.is_file():
            raise ObservationUnavailable("weights_missing", "The model weights are not provisioned.")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != str(manifest.get("digest", "")):
            raise ObservationUnavailable("weights_digest_mismatch", "The model weights do not match the manifest.")
        return path

    async def observe(self, window: WindowPlan, *, analysis_id: uuid.UUID) -> dict[str, Any]:
        weights = self._weights()
        if not self._command:
            raise ObservationUnavailable(
                "observation_unconfigured", "No local observation command is configured."
            )
        request = {
            "analysis_id": str(analysis_id),
            "window_id": str(window.window_id),
            "window_index": window.window_index,
            "core_start_ms": window.core_start_ms,
            "core_end_ms": window.core_end_ms,
            "context_start_ms": window.context_start_ms,
            "context_end_ms": window.context_end_ms,
            "input_digest": window.input_digest,
            "weights": str(weights),
        }
        process = await asyncio.create_subprocess_exec(
            self._command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, _ = await asyncio.wait_for(
                process.communicate(json.dumps(request).encode("utf-8")), timeout=300
            )
        except asyncio.TimeoutError as exc:
            process.kill()
            await process.wait()
            raise ObservationUnavailable("observation_timeout", "The local observation timed out.") from exc
        if process.returncode != 0:
            raise ObservationUnavailable("observation_failed", "The local observation failed.")
        try:
            document = json.loads(stdout.decode("utf-8", "replace"))
        except json.JSONDecodeError as exc:
            raise ObservationUnavailable("observation_unreadable", "The local observation returned no document.") from exc
        observations = document.get("observations") if isinstance(document, dict) else None
        if not isinstance(observations, list):
            raise ObservationUnavailable("observation_unreadable", "The observation output has no list.")
        return {
            "simulated": False,
            "window_index": window.window_index,
            "runtime": str((self._manifest or {}).get("runtime", "local")),
            "observations": observations,
        }


class PipelineObservationAdapter:
    """FFmpeg/OCR pipeline over approved local media; promotes guarded segments."""

    name = "pipeline"

    def __init__(self, settings: Any, *, workspace_id: uuid.UUID, manifest_id: Any = None) -> None:
        self._settings = settings
        self._workspace_id = workspace_id
        self._manifest_id = uuid.UUID(str(manifest_id)) if manifest_id else None

    async def observe(self, window: WindowPlan, *, analysis_id: uuid.UUID) -> dict[str, Any]:
        raise ObservationUnavailable(
            "pipeline_connection_required", "The pipeline needs a database connection."
        )

    async def observe_with(
        self, connection: AsyncConnection, window: WindowPlan, analysis_id: uuid.UUID
    ) -> dict[str, Any]:
        from . import observation as pipeline

        row = await _one(
            connection,
            "SELECT asset_id FROM app.analyses WHERE workspace_id = %s AND id = %s",
            (self._workspace_id, analysis_id),
        )
        if row is None:
            raise ObservationUnavailable("analysis_missing", "The analysis row is missing.")
        try:
            result = await pipeline.process_window(
                connection,
                self._settings,
                workspace_id=self._workspace_id,
                analysis_id=analysis_id,
                asset_id=row[0],
                window_index=window.window_index,
                core_start_ms=window.core_start_ms,
                core_end_ms=window.core_end_ms,
                manifest_id=self._manifest_id,
            )
        except pipeline.PipelineUnavailable as exc:
            raise ObservationUnavailable(exc.code, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - a decode refusal stops the window visibly
            logger.warning(
                "analysis_pipeline_failed",
                extra={"event": "analysis_pipeline_failed", "code": type(exc).__name__},
                exc_info=True,
            )
            raise ObservationUnavailable(
                "decode_failed", "The local pipeline could not decode this window."
            ) from exc
        return {
            "simulated": False,
            "observations": result["observations"],
            "frames": result["frames"],
            "tracks": result["tracks"],
            "latency_ms": result["latency_ms"],
        }


def build_adapter(
    settings: Any,
    manifest: Mapping[str, Any] | None,
    *,
    workspace_id: uuid.UUID | None = None,
) -> ObservationAdapter:
    """Select the adapter from configuration; only local providers exist."""
    provider = str(getattr(settings, "analysis_provider", "local"))
    if provider == "simulated":
        return SimulatedObservationAdapter()
    if provider == "pipeline":
        if workspace_id is None:
            raise ObservationUnavailable("workspace_required", "The pipeline adapter needs its workspace.")
        return PipelineObservationAdapter(
            settings,
            workspace_id=workspace_id,
            manifest_id=manifest.get("id") if manifest else None,
        )
    return LocalObservationAdapter(
        models_root=Path(str(getattr(settings, "analysis_models_root", "data/offline/models"))),
        manifest=manifest,
        command=getattr(settings, "analysis_observation_command", None),
    )


async def load_model_manifest(
    connection: AsyncConnection, workspace_id: uuid.UUID, name: str = "observation"
) -> dict[str, Any] | None:
    row = await _one(
        connection,
        """
        SELECT id, name, runtime, version, provenance, license, digest, evaluation_disposition, state
        FROM app.model_manifests
        WHERE workspace_id = %s AND name = %s AND state = 'active'
        ORDER BY created_at DESC LIMIT 1
        """,
        (workspace_id, name),
    )
    if row is None or row[7] != "accepted":
        return None
    return {
        "id": row[0],
        "name": row[1],
        "runtime": row[2],
        "version": row[3],
        "provenance": row[4],
        "license": row[5],
        "digest": row[6],
        "evaluation_disposition": row[7],
        "state": row[8],
    }


async def begin_idempotent(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    *,
    scope: str,
    key: str,
    digest: str,
) -> dict[str, Any] | None:
    """Return the stored result of an identical replay; refuse changed content."""
    if not key or len(key) > 200:
        raise AnalysisError(428, "idempotency_required", "Send an Idempotency-Key for this command.")
    if len(digest) != 64:
        raise AnalysisError(500, "unexpected", "The request digest could not be computed.")
    row = await _one(
        connection,
        """
        SELECT body_digest, result FROM app.idempotency_keys
        WHERE workspace_id = %s AND actor_user_id = %s AND scope = %s AND request_key = %s
        """,
        (workspace_id, user_id, scope, key),
    )
    if row is None:
        return None
    if row[0] != digest:
        raise AnalysisError(409, "key_reused", "That Idempotency-Key was used for different content.")
    return dict(row[1] or {})


async def complete_idempotent(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    *,
    scope: str,
    key: str,
    digest: str,
    resource_kind: str,
    resource_id: uuid.UUID,
    result: Mapping[str, Any],
) -> None:
    await connection.execute(
        """
        INSERT INTO app.idempotency_keys
          (workspace_id, actor_user_id, scope, request_key, body_digest, resource_kind, resource_id, result, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now() + interval '72 hours')
        ON CONFLICT (workspace_id, actor_user_id, scope, request_key) DO NOTHING
        """,
        (workspace_id, user_id, scope, key, digest, resource_kind, resource_id, Jsonb(dict(result))),
    )


def command_digest(*parts: object) -> str:
    return hashlib.sha256("|".join(str(part) for part in parts).encode("utf-8")).hexdigest()
