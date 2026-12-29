"""Preview approval, analysis consent, guarded reads and discard (B11).

A verified source is immutable, but it is not playable or analysable by default.
Playing needs a persisted approval of the original's digest; analysing needs a
separate consent grant. Every read re-checks membership, source state, generation
and approval, so a revoked session, a withdrawn consent or a discarded asset
blocks the next request instead of relying on an earlier decision.

Discard revokes both decisions, marks the asset deleted and journals a purge job
before the bytes are removed, so cleanup is recorded rather than assumed.
"""
from __future__ import annotations

import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from psycopg import AsyncConnection, AsyncCursor
from psycopg.types.json import Jsonb

from . import accounts, media

BUILDER_ROLES = frozenset({"owner", "admin", "builder"})
ADMIN_ROLES = frozenset({"owner", "admin"})
CODEC_CONTENT_TYPES = {
    "h264": "video/mp4",
    "hevc": "video/mp4",
    "vp9": "video/webm",
    "av1": "video/mp4",
}
DEFAULT_CONTENT_TYPE = "application/octet-stream"
CHUNK = 65_536


class RangeUnsatisfiable(media.MediaError):
    """A range request that cannot be satisfied; carries the real size."""

    def __init__(self, size: int) -> None:
        super().__init__(416, "range_not_satisfiable", "That range is outside the recording.")
        self.size = size


@dataclass(frozen=True)
class ApprovalView:
    asset_id: uuid.UUID
    render_sha256: str
    source_generation: int
    plan_revision: int
    state: str
    approved_at: datetime
    revoked_at: datetime | None


@dataclass(frozen=True)
class ConsentView:
    asset_id: uuid.UUID
    purpose: str
    revision: int
    state: str
    granted_at: datetime
    withdrawn_at: datetime | None


@dataclass(frozen=True)
class SourceGuard:
    asset_id: uuid.UUID
    generation: int
    size_bytes: int
    sha256: str
    locator: str
    codec: str
    epoch: int
    path: Path
    content_type: str


@dataclass(frozen=True)
class RangeSlice:
    start: int
    end: int
    size: int
    content_type: str
    partial: bool


@dataclass(frozen=True)
class PurgeView:
    asset_id: uuid.UUID
    job_id: uuid.UUID
    state: str
    scheduled_at: datetime
    completed_at: datetime | None
    bytes_removed: int


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


async def _role(connection: AsyncConnection, workspace_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    return await accounts._membership_role(connection, workspace_id, user_id)


async def _verified_asset(
    connection: AsyncConnection, workspace_id: uuid.UUID, asset_id: uuid.UUID
) -> tuple:
    """The one shape every decision and read starts from."""
    row = await _one(
        connection,
        """
        SELECT a.id, a.created_by, a.generation, a.state, a.locator, a.sha256, a.verified_bytes,
               e.epoch, e.codec, e.state, a.version,
               (a.deletion_deadline IS NOT NULL AND a.deletion_deadline <= now()) AS retention_due
        FROM app.assets a
        JOIN app.recording_epochs e ON e.asset_id = a.id AND e.workspace_id = a.workspace_id
        WHERE a.workspace_id = %s AND a.id = %s
        ORDER BY e.epoch DESC
        LIMIT 1
        """,
        (workspace_id, asset_id),
    )
    if row is None:
        raise media.MediaError(404, "not_found", "Recording not found.")
    if row[3] == "deleted":
        raise media.MediaError(409, "asset_deleted", "This recording was discarded.")
    if row[11]:
        # The retention deadline blocks reads immediately, before any purge runs.
        raise media.MediaError(409, "asset_deleted", "This recording reached its retention limit.")
    if row[3] != "verified" or row[5] is None or row[6] is None or row[9] != "verified":
        raise media.MediaError(409, "source_not_verified", "Verify the recording before using it.")
    return row



async def approve_preview(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    *,
    source_generation: int,
    plan_revision: int,
    render_sha256: str,
) -> ApprovalView:
    """Creator-only approval of the immutable original as the preview identity."""
    if await _role(connection, workspace_id, user_id) is None:
        raise media.MediaError(404, "not_found", "Recording not found.")
    asset = await _verified_asset(connection, workspace_id, asset_id)
    if str(asset[1]) != str(user_id):
        raise media.MediaError(403, "creator_only", "Only the creator may approve this preview.")
    if int(asset[2]) != source_generation:
        raise media.MediaError(409, "generation_mismatch", "This is not the current generation.")
    if asset[5] != render_sha256.strip().lower():
        raise media.MediaError(
            409,
            "render_mismatch",
            "The approved digest is not the verified original. Editable renders are not part of this release.",
        )
    row = await _one(
        connection,
        """
        INSERT INTO app.preview_approvals
          (workspace_id, asset_id, approver_user_id, source_generation, plan_revision, render_sha256)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (asset_id) DO UPDATE
          SET approver_user_id = excluded.approver_user_id,
              source_generation = excluded.source_generation,
              plan_revision = excluded.plan_revision,
              render_sha256 = excluded.render_sha256,
              state = 'active',
              approved_at = now(),
              revoked_at = NULL
        RETURNING asset_id, render_sha256, source_generation, plan_revision, state, approved_at, revoked_at
        """,
        (workspace_id, asset_id, user_id, source_generation, plan_revision, render_sha256),
    )
    if row is None:  # pragma: no cover
        raise RuntimeError("approval was not stored")
    return ApprovalView(*row)


async def decide_consent(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    *,
    decision: str,
    purpose: str,
) -> ConsentView:
    """Separate analysis consent: a grant needs approval, withdrawal is immediate."""
    role = await _role(connection, workspace_id, user_id)
    if role is None:
        raise media.MediaError(404, "not_found", "Recording not found.")
    asset = await _verified_asset(connection, workspace_id, asset_id)
    creator = str(asset[1]) == str(user_id)
    if purpose != "analysis":
        raise media.MediaError(422, "unsupported_purpose", "Only analysis consent exists in this build.")
    if decision == "withdraw":
        if not creator and role not in ADMIN_ROLES:
            raise media.MediaError(403, "creator_only", "Only the creator or an admin may withdraw consent.")
        row = await _one(
            connection,
            """
            UPDATE app.consent_grants
            SET state = 'withdrawn', withdrawn_at = now(), revision = revision + 1
            WHERE workspace_id = %s AND asset_id = %s AND purpose = %s
            RETURNING asset_id, purpose, revision, state, granted_at, withdrawn_at
            """,
            (workspace_id, asset_id, purpose),
        )
        if row is None:
            raise media.MediaError(404, "consent_missing", "No consent exists to withdraw.")
        return ConsentView(*row)

    if decision != "grant":
        raise media.MediaError(422, "invalid_decision", "Choose grant or withdraw.")
    if not creator:
        raise media.MediaError(403, "creator_only", "Only the creator may grant analysis consent.")
    approval = await _one(
        connection,
        "SELECT state FROM app.preview_approvals WHERE workspace_id = %s AND asset_id = %s",
        (workspace_id, asset_id),
    )
    if approval is None or approval[0] != "active":
        raise media.MediaError(403, "approval_required", "Approve the preview before allowing analysis.")
    row = await _one(
        connection,
        """
        INSERT INTO app.consent_grants (workspace_id, asset_id, granted_by, purpose, state)
        VALUES (%s, %s, %s, %s, 'active')
        ON CONFLICT (asset_id, purpose) DO UPDATE
          SET state = 'active',
              granted_by = excluded.granted_by,
              granted_at = now(),
              withdrawn_at = NULL,
              revision = app.consent_grants.revision + 1
        RETURNING asset_id, purpose, revision, state, granted_at, withdrawn_at
        """,
        (workspace_id, asset_id, user_id, purpose),
    )
    if row is None:  # pragma: no cover
        raise RuntimeError("consent was not stored")
    return ConsentView(*row)


async def source_guard(
    connection: AsyncConnection,
    settings: Any,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    *,
    purpose: str,
) -> SourceGuard:
    """Re-check membership, source state and the decisions a purpose needs."""
    if await _role(connection, workspace_id, user_id) is None:
        raise media.MediaError(404, "not_found", "Recording not found.")
    asset = await _verified_asset(connection, workspace_id, asset_id)
    approval = await _one(
        connection,
        "SELECT state FROM app.preview_approvals WHERE workspace_id = %s AND asset_id = %s",
        (workspace_id, asset_id),
    )
    if approval is None or approval[0] != "active":
        raise media.MediaError(403, "approval_required", "Approve the preview before reading it.")
    if purpose == "analysis":
        consent = await _one(
            connection,
            """
            SELECT state FROM app.consent_grants
            WHERE workspace_id = %s AND asset_id = %s AND purpose = 'analysis'
            """,
            (workspace_id, asset_id),
        )
        if consent is None or consent[0] != "active":
            raise media.MediaError(403, "consent_required", "Analysis consent was withdrawn or never granted.")
    directory = media.asset_directory(settings, asset[4])
    epoch = int(asset[7])
    path = directory / f"epoch-{epoch}" / "source.bin"
    if not path.exists():
        raise media.MediaError(409, "source_missing", "The verified file is missing on disk.")
    content_type = CODEC_CONTENT_TYPES.get(str(asset[8]), DEFAULT_CONTENT_TYPE)
    return SourceGuard(
        asset_id=asset[0],
        generation=int(asset[2]),
        size_bytes=int(asset[6]),
        sha256=str(asset[5]),
        locator=str(asset[4]),
        codec=str(asset[8]),
        epoch=epoch,
        path=path,
        content_type=content_type,
    )


def parse_range(header: str | None, size: int) -> tuple[int, int, bool] | None:
    """One byte range only. Returns inclusive bounds or raises 416."""
    if header is None or header.strip() == "":
        return None
    value = header.strip()
    if not value.lower().startswith("bytes="):
        raise RangeUnsatisfiable(size)
    spec = value.split("=", 1)[1].strip()
    if "," in spec or spec == "":
        raise RangeUnsatisfiable(size)
    start_text, _, end_text = spec.partition("-")
    try:
        if start_text == "":
            length = int(end_text)
            if length <= 0:
                raise RangeUnsatisfiable(size)
            start = max(size - length, 0)
            end = size - 1
        else:
            start = int(start_text)
            end = size - 1 if end_text == "" else min(int(end_text), size - 1)
    except ValueError as exc:
        raise RangeUnsatisfiable(size) from exc
    if start < 0 or start >= size or end < start:
        raise RangeUnsatisfiable(size)
    return start, end, True


async def read_range(
    connection: AsyncConnection,
    settings: Any,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    *,
    range_header: str | None,
) -> tuple[SourceGuard, RangeSlice]:
    """A checked read: the guard runs on every request, never from a cache."""
    guard = await source_guard(
        connection, settings, user_id, workspace_id, asset_id, purpose="preview"
    )
    parsed = parse_range(range_header, guard.size_bytes)
    if parsed is None:
        return guard, RangeSlice(0, guard.size_bytes - 1, guard.size_bytes, guard.content_type, False)
    start, end, partial = parsed
    return guard, RangeSlice(start, end, guard.size_bytes, guard.content_type, partial)


def stream_slice(path: Path, start: int, length: int) -> Iterator[bytes]:
    """Read exactly the requested window in bounded chunks; nothing is buffered whole."""
    remaining = length
    with path.open("rb") as handle:
        handle.seek(start)
        while remaining > 0:
            chunk = handle.read(min(CHUNK, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


async def discard_asset(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
) -> tuple[PurgeView, str]:
    """Fence access, revoke decisions and journal a purge; the caller removes bytes."""
    role = await _role(connection, workspace_id, user_id)
    if role is None:
        raise media.MediaError(404, "not_found", "Recording not found.")
    if role not in BUILDER_ROLES:
        raise media.MediaError(403, "insufficient_role", "Only a builder or above may discard a recording.")
    asset = await _one(
        connection,
        """
        SELECT id, created_by, locator, state,
               coalesce((SELECT sum(p.length_bytes) FROM app.media_parts p
                         WHERE p.workspace_id = a.workspace_id AND p.asset_id = a.id), 0),
               generation
        FROM app.assets a
        WHERE a.workspace_id = %s AND a.id = %s
        """,
        (workspace_id, asset_id),
    )
    if asset is None:
        raise media.MediaError(404, "not_found", "Recording not found.")

    await connection.execute(
        """
        UPDATE app.assets SET state = 'deleted', version = version + 1, updated_at = now()
        WHERE workspace_id = %s AND id = %s
        """,
        (workspace_id, asset_id),
    )
    await connection.execute(
        """
        UPDATE app.preview_approvals SET state = 'revoked', revoked_at = now()
        WHERE workspace_id = %s AND asset_id = %s AND state = 'active'
        """,
        (workspace_id, asset_id),
    )
    await connection.execute(
        """
        UPDATE app.consent_grants
        SET state = 'withdrawn', withdrawn_at = now(), revision = revision + 1
        WHERE workspace_id = %s AND asset_id = %s AND state = 'active'
        """,
        (workspace_id, asset_id),
    )
    job = await _one(
        connection,
        """
        INSERT INTO app.purge_jobs
          (workspace_id, asset_id, requested_by, locator, reason, generation, next_attempt_at)
        VALUES (%s, %s, %s, %s, 'discard', %s, now())
        ON CONFLICT (asset_id) DO UPDATE
          SET state = 'scheduled', scheduled_at = now(), completed_at = NULL, detail = '{}'::jsonb,
              generation = excluded.generation, attempts = 0, next_attempt_at = now(),
              updated_at = now()
        RETURNING id, state, scheduled_at, completed_at
        """,
        (workspace_id, asset_id, user_id, asset[2], int(asset[5])),
    )
    if job is None:  # pragma: no cover
        raise RuntimeError("purge job was not stored")
    return PurgeView(asset_id, job[0], job[1], job[2], job[3], int(asset[4])), str(asset[2])


async def finish_purge(
    connection: AsyncConnection,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    job_id: uuid.UUID,
    *,
    removed: int,
    error: str | None,
) -> PurgeView:
    """Record what the cleanup actually did; never report an unperformed delete.

    When derived rows still exist the task stays scheduled for the retention
    worker, so a discard can never drop the remaining obligation.
    """
    failed = error is not None
    row = await _one(
        connection,
        """
        UPDATE app.purge_jobs j
        SET state = CASE
              WHEN %s THEN 'failed'
              WHEN EXISTS (SELECT 1 FROM app.analyses a
                           WHERE a.workspace_id = j.workspace_id AND a.asset_id = j.asset_id)
              THEN 'scheduled'
              ELSE 'done'
            END,
            completed_at = CASE
              WHEN (NOT %s) AND EXISTS (SELECT 1 FROM app.analyses a
                                        WHERE a.workspace_id = j.workspace_id AND a.asset_id = j.asset_id)
              THEN NULL
              ELSE now()
            END,
            updated_at = now(),
            next_attempt_at = now(),
            detail = coalesce(j.detail, '{}'::jsonb) || %s
        WHERE j.workspace_id = %s AND j.asset_id = %s AND j.id = %s
        RETURNING j.id, j.state, j.scheduled_at, j.completed_at,
                  coalesce((j.detail->>'bytes_removed')::bigint, 0)
        """,
        (
            failed,
            failed,
            Jsonb({"bytes_removed": removed, **({"error": error} if failed else {})}),
            workspace_id,
            asset_id,
            job_id,
        ),
    )
    if row is None:  # pragma: no cover
        raise media.MediaError(404, "purge_missing", "No purge job exists for this recording.")
    return PurgeView(asset_id, row[0], row[1], row[2], row[3], int(row[4]))


def remove_directory(path: Path) -> int:
    """Remove a recording directory and return the bytes it held."""
    removed = 0
    if not path.exists():
        return removed
    for item in path.rglob("*"):
        if item.is_file():
            try:
                removed += item.stat().st_size
            except OSError:
                continue
    shutil.rmtree(path, ignore_errors=True)
    return removed
