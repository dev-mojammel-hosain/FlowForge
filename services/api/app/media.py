"""Bounded import storage: admission, durable parts, sealing and verification.

Bytes live on disk under `settings.media_root`, never in Postgres. A part write is
staged, flushed, renamed into place and only then recorded, so a crash between
flush and commit leaves a `.tmp` file the next run ignores and sweeps. Admission
is the only path that creates an asset: it takes a volume lock, checks the
declared bytes against the declared capacity minus reservations and the database
reserve, and records a reservation in the same commit.

Verified media is separate from accepted bytes: an epoch is `sealed` when the
ordered parts tile the declared size, and `verified` only after the reconstructed
file's SHA-256 matches the expected source hash.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg import AsyncConnection, AsyncCursor
from psycopg.types.json import Jsonb

from . import accounts, capacity

BUILDER_ROLES = frozenset({"owner", "admin", "builder"})
VOLUME = "local"
MAX_PART_BYTES = 67_108_864
MIN_PART_BYTES = 1024
DEFAULT_PART_SIZE = 8_388_608
RESERVATION_TTL = capacity.RESERVATION_TTL
DIGEST = r"^[a-f0-9]{64}$"


class MediaError(Exception):
    """Refused media operation with a stable code and status."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True)
class VolumeSnapshot:
    volume: str
    usable_bytes: int
    reserved_bytes: int
    used_bytes: int
    reserve_bytes: int

    @property
    def available_bytes(self) -> int:
        """Logical quota left. The physical floors are enforced separately."""
        return max(self.usable_bytes - self.reserved_bytes - self.used_bytes, 0)


@dataclass(frozen=True)
class Admission:
    asset_id: uuid.UUID
    session_id: uuid.UUID
    generation: int
    part_size: int
    locator: str
    volume: VolumeSnapshot


@dataclass(frozen=True)
class PartReceipt:
    ordinal: int
    offset: int
    length: int
    sha256: str
    receipt: uuid.UUID
    duplicate: bool


@dataclass(frozen=True)
class EpochView:
    epoch: int
    state: str
    total_bytes: int | None
    part_count: int | None
    manifest_sha256: str | None
    source_sha256: str | None
    probe: dict[str, Any]


@dataclass(frozen=True)
class Completion:
    asset_id: uuid.UUID
    epoch: int
    verified_bytes: int
    sha256: str
    manifest_sha256: str
    probe: dict[str, Any]
    file_name: str


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


async def _role(connection: AsyncConnection, workspace_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    return await accounts._membership_role(connection, workspace_id, user_id)


def _require_builder(role: str | None) -> None:
    if role is None:
        raise accounts.WorkspaceMissing()
    if role not in BUILDER_ROLES:
        raise accounts.RoleForbidden()


def media_root(settings: Any) -> Path:
    return Path(str(settings.media_root)).expanduser().resolve()


def asset_directory(settings: Any, locator: str) -> Path:
    root = media_root(settings)
    directory = (root / locator).resolve()
    if root not in directory.parents and directory != root:
        raise MediaError(400, "invalid_locator", "That storage path is outside the media volume.")
    return directory


async def volume_snapshot(
    connection: AsyncConnection, settings: Any | None = None
) -> VolumeSnapshot:
    """Report the logical quota with the effective reserve floor."""
    if settings is not None:
        try:
            state = await capacity.inspect(connection, settings)
        except capacity.CapacityRefused as exc:
            raise MediaError(exc.status_code, exc.code, exc.message) from exc
        media = state.volume(state.media_volume)
        return VolumeSnapshot(
            volume=media.volume,
            usable_bytes=media.usable_bytes,
            reserved_bytes=media.reserved_bytes,
            used_bytes=media.used_bytes,
            reserve_bytes=media.floor_bytes,
        )
    row = await _one(
        connection,
        """
        SELECT u.volume, u.usable_bytes, u.reserved_bytes, u.used_bytes, v.usable_reserve_bytes
        FROM app.storage_usage u
        JOIN app.volumes v ON v.id = u.volume
        WHERE u.volume = %s
        """,
        (VOLUME,),
    )
    if row is None:
        raise MediaError(503, "volume_missing", "The media volume is not provisioned.")
    return VolumeSnapshot(
        volume=str(row[0]),
        usable_bytes=int(row[1]),
        reserved_bytes=int(row[2]),
        used_bytes=int(row[3]),
        reserve_bytes=int(row[4]),
    )



async def admit(
    connection: AsyncConnection,
    settings: Any,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    *,
    declared_bytes: int,
    part_size: int,
    measure: capacity.FreeSpace | None = None,
) -> Admission:
    """Reserve capacity and create the asset, session and path in one commit."""
    _require_builder(await _role(connection, workspace_id, user_id))
    if not MIN_PART_BYTES <= part_size <= MAX_PART_BYTES:
        raise MediaError(422, "invalid_part_size", "Choose a part size between 1 KiB and 64 MiB.")
    if declared_bytes < 1:
        raise MediaError(422, "invalid_size", "Declare at least one byte.")

    # One writer per volume: capacity.admit holds the advisory locks, reclaims
    # stale capacity and proves the quota and physical inequalities before any
    # row exists, so a refusal creates nothing.
    try:
        capability = await capacity.admit(
            connection, settings, requested_bytes=declared_bytes, measure=measure
        )
    except capacity.CapacityRefused as exc:
        raise MediaError(exc.status_code, exc.code, exc.message) from exc
    media = capability.volume(capability.media_volume)
    snapshot = VolumeSnapshot(
        media.volume, media.usable_bytes, media.reserved_bytes, media.used_bytes, media.floor_bytes
    )

    asset_id = uuid.uuid4()
    locator = f"ws/{workspace_id}/assets/{asset_id}/gen1"
    await connection.execute(
        """
        INSERT INTO app.assets (id, workspace_id, created_by, declared_bytes, volume, locator, deletion_deadline)
        VALUES (%s, %s, %s, %s, %s, %s, now() + interval '14 days')
        """,
        (asset_id, workspace_id, user_id, declared_bytes, VOLUME, locator),
    )
    session = await _one(
        connection,
        """
        INSERT INTO app.upload_sessions (workspace_id, asset_id, actor_user_id, generation, part_size)
        VALUES (%s, %s, %s, 1, %s)
        RETURNING id
        """,
        (workspace_id, asset_id, user_id, part_size),
    )
    if session is None:  # pragma: no cover - the insert returns a row or raises
        raise RuntimeError("upload session was not stored")
    await capacity.reserve(
        connection,
        workspace_id=workspace_id,
        asset_id=asset_id,
        user_id=user_id,
        requested_bytes=declared_bytes,
        volume=VOLUME,
    )
    asset_directory(settings, locator).mkdir(parents=True, exist_ok=True)
    return Admission(
        asset_id=asset_id,
        session_id=session[0],
        generation=1,
        part_size=part_size,
        locator=locator,
        volume=snapshot,
    )


async def _asset_row(
    connection: AsyncConnection, workspace_id: uuid.UUID, asset_id: uuid.UUID
) -> tuple | None:
    return await _one(
        connection,
        """
        SELECT a.id, a.generation, a.declared_bytes, a.state, a.locator, a.verified_bytes, a.sha256,
               s.id, s.part_size, s.state, s.actor_user_id
        FROM app.assets a
        JOIN app.upload_sessions s ON s.asset_id = a.id
        WHERE a.workspace_id = %s AND a.id = %s
        """,
        (workspace_id, asset_id),
    )


async def read_asset(
    connection: AsyncConnection, user_id: uuid.UUID, workspace_id: uuid.UUID, asset_id: uuid.UUID
) -> tuple:
    if await _role(connection, workspace_id, user_id) is None:
        raise accounts.WorkspaceMissing()
    row = await _asset_row(connection, workspace_id, asset_id)
    if row is None:
        raise MediaError(404, "not_found", "Recording not found.")
    epoch = await _one(
        connection,
        """
        SELECT epoch, state, total_bytes, part_count, manifest_sha256, source_sha256, probe
        FROM app.recording_epochs
        WHERE workspace_id = %s AND asset_id = %s
        ORDER BY epoch DESC LIMIT 1
        """,
        (workspace_id, asset_id),
    )
    approval = await _one(
        connection,
        """
        SELECT state, plan_revision, approved_at FROM app.preview_approvals
        WHERE workspace_id = %s AND asset_id = %s
        """,
        (workspace_id, asset_id),
    )
    consent = await _one(
        connection,
        """
        SELECT state, revision, granted_at FROM app.consent_grants
        WHERE workspace_id = %s AND asset_id = %s AND purpose = 'analysis'
        """,
        (workspace_id, asset_id),
    )
    return row, epoch, approval, consent


async def open_epoch(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    *,
    codec: str,
) -> EpochView:
    _require_builder(await _role(connection, workspace_id, user_id))
    row = await _asset_row(connection, workspace_id, asset_id)
    if row is None:
        raise MediaError(404, "not_found", "Recording not found.")
    if str(row[10]) != str(user_id):
        raise MediaError(403, "session_owner_only", "Only the uploader may open this epoch.")
    if row[9] != "open":
        raise MediaError(409, "session_closed", "This upload session is closed.")
    existing = await _one(
        connection,
        """
        SELECT epoch, state, total_bytes, part_count, manifest_sha256, source_sha256, probe
        FROM app.recording_epochs WHERE workspace_id = %s AND asset_id = %s AND epoch = 1
        """,
        (workspace_id, asset_id),
    )
    if existing is not None:
        return EpochView(1, existing[1], existing[2], existing[3], existing[4], existing[5], existing[6])
    inserted = await _one(
        connection,
        """
        INSERT INTO app.recording_epochs (workspace_id, asset_id, epoch, codec)
        VALUES (%s, %s, 1, %s)
        RETURNING epoch, state, total_bytes, part_count, manifest_sha256, source_sha256, probe
        """,
        (workspace_id, asset_id, codec),
    )
    if inserted is None:  # pragma: no cover
        raise RuntimeError("epoch was not stored")
    await connection.execute(
        "UPDATE app.assets SET state = 'uploading', updated_at = now() WHERE workspace_id = %s AND id = %s",
        (workspace_id, asset_id),
    )
    return EpochView(1, inserted[1], inserted[2], inserted[3], inserted[4], inserted[5], inserted[6])


async def put_part(
    connection: AsyncConnection,
    settings: Any,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    epoch_number: int,
    ordinal: int,
    *,
    offset: int,
    length: int,
    sha256: str,
    body: bytes,
    measure: capacity.FreeSpace | None = None,
) -> PartReceipt:
    """Stage, flush, publish and then record one part; a replay is idempotent."""
    _require_builder(await _role(connection, workspace_id, user_id))
    row = await _asset_row(connection, workspace_id, asset_id)
    if row is None:
        raise MediaError(404, "not_found", "Recording not found.")
    if str(row[10]) != str(user_id):
        raise MediaError(403, "session_owner_only", "Only the uploader may write parts for this recording.")
    if row[9] != "open":
        raise MediaError(409, "session_closed", "This upload session is closed.")
    if epoch_number != 1:
        raise MediaError(409, "generation_unsupported", "This build supports one epoch per recording.")
    part_size = int(row[8])
    declared = int(row[2])
    if length != len(body):
        raise MediaError(400, "length_mismatch", "The declared length is not the body length.")
    if length > part_size:
        raise MediaError(413, "part_too_large", "That part is larger than the agreed part size.")
    if offset < 0 or offset + length > declared:
        raise MediaError(409, "range_outside_asset", "That range is outside the declared recording size.")
    digest = hashlib.sha256(body).hexdigest()
    if digest != sha256.strip().lower():
        raise MediaError(400, "digest_mismatch", "The part digest does not match its bytes.")

    epoch = await _one(
        connection,
        "SELECT state FROM app.recording_epochs WHERE workspace_id = %s AND asset_id = %s AND epoch = %s",
        (workspace_id, asset_id, epoch_number),
    )
    if epoch is None:
        raise MediaError(404, "epoch_not_found", "Open the epoch before writing parts.")
    if epoch[0] != "open":
        raise MediaError(409, "epoch_closed", "This epoch is closed.")

    # Refresh capacity before accepting another part. A live reservation is
    # renewed in database time; an expired one is settled and reacquired with a
    # new fence generation, and a refusal here writes no bytes.
    try:
        await capacity.ensure_active(
            connection,
            settings,
            workspace_id=workspace_id,
            asset_id=asset_id,
            user_id=user_id,
            declared_bytes=declared,
            measure=measure,
        )
    except capacity.CapacityRefused as exc:
        raise MediaError(exc.status_code, exc.code, exc.message) from exc

    existing = await _one(
        connection,
        """
        SELECT offset_bytes, length_bytes, sha256, receipt FROM app.media_parts
        WHERE workspace_id = %s AND asset_id = %s AND epoch = %s AND ordinal = %s
        """,
        (workspace_id, asset_id, epoch_number, ordinal),
    )
    if existing is not None:
        if int(existing[0]) == offset and int(existing[1]) == length and existing[2] == digest:
            return PartReceipt(ordinal, offset, length, digest, existing[3], True)
        raise MediaError(409, "part_conflict", "That ordinal already holds different content.")

    directory = asset_directory(settings, row[4]) / f"epoch-{epoch_number}"
    directory.mkdir(parents=True, exist_ok=True)
    receipt = uuid.uuid4()
    staged = directory / f"{ordinal:06d}.{receipt}.tmp"
    final = directory / f"{ordinal:06d}.part"
    with staged.open("wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(staged, final)

    try:
        await connection.execute(
            """
            INSERT INTO app.media_parts
              (workspace_id, asset_id, epoch, ordinal, offset_bytes, length_bytes, sha256, receipt)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (workspace_id, asset_id, epoch_number, ordinal, offset, length, digest, receipt),
        )
    except Exception as exc:  # a racing writer holds this position or ordinal
        final.unlink(missing_ok=True)
        raise MediaError(409, "position_conflict", "Another part already occupies that range.") from exc
    return PartReceipt(ordinal, offset, length, digest, receipt, False)


async def list_parts(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    *,
    epoch_number: int,
) -> tuple[list[tuple], list[dict[str, int]], int]:
    if await _role(connection, workspace_id, user_id) is None:
        raise accounts.WorkspaceMissing()
    row = await _asset_row(connection, workspace_id, asset_id)
    if row is None:
        raise MediaError(404, "not_found", "Recording not found.")
    parts = await _all(
        connection,
        """
        SELECT ordinal, offset_bytes, length_bytes, sha256, receipt
        FROM app.media_parts
        WHERE workspace_id = %s AND asset_id = %s AND epoch = %s
        ORDER BY offset_bytes
        """,
        (workspace_id, asset_id, epoch_number),
    )
    gaps: list[dict[str, int]] = []
    cursor = 0
    for part in parts:
        start = int(part[1])
        if start > cursor:
            gaps.append({"start": cursor, "length": start - cursor})
        cursor = max(cursor, start + int(part[2]))
    declared = int(row[2])
    if cursor < declared:
        gaps.append({"start": cursor, "length": declared - cursor})
    return parts, gaps, declared


def probe_file(path: Path, ffprobe: str = "ffprobe") -> dict[str, Any]:
    """Probe the reconstructed file when FFprobe exists; never invent a result."""
    executable = shutil.which(ffprobe)
    if executable is None:
        return {"available": False, "reason": "ffprobe_missing"}
    try:
        result = subprocess.run(
            [executable, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": False, "reason": type(exc).__name__}
    if result.returncode != 0:
        return {"available": False, "reason": f"ffprobe_exit_{result.returncode}"}
    try:
        document = json.loads(result.stdout.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return {"available": False, "reason": "ffprobe_unreadable"}
    streams = document.get("streams") or []
    video = next((stream for stream in streams if stream.get("codec_type") == "video"), {})
    duration = (document.get("format") or {}).get("duration")
    return {
        "available": True,
        "codec": video.get("codec_name"),
        "width": video.get("width"),
        "height": video.get("height"),
        "duration_seconds": float(duration) if duration not in (None, "N/A") else None,
    }


async def close_epoch(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    epoch_number: int,
    *,
    total_bytes: int,
    part_count: int,
    index_revision: int,
    expected_sha256: str | None,
) -> EpochView:
    """Seal the ordered parts into a manifest; accepted bytes are not verified yet."""
    _require_builder(await _role(connection, workspace_id, user_id))
    row = await _asset_row(connection, workspace_id, asset_id)
    if row is None:
        raise MediaError(404, "not_found", "Recording not found.")
    if str(row[10]) != str(user_id):
        raise MediaError(403, "session_owner_only", "Only the uploader may close this epoch.")
    if epoch_number != 1:
        raise MediaError(409, "generation_unsupported", "This build supports one epoch per recording.")
    epoch = await _one(
        connection,
        """
        SELECT state FROM app.recording_epochs
        WHERE workspace_id = %s AND asset_id = %s AND epoch = %s
        """,
        (workspace_id, asset_id, epoch_number),
    )
    if epoch is None:
        raise MediaError(404, "epoch_not_found", "Open the epoch before closing it.")
    if epoch[0] == "verified":
        raise MediaError(409, "already_verified", "This epoch is already verified.")
    parts = await _all(
        connection,
        """
        SELECT ordinal, offset_bytes, length_bytes, sha256
        FROM app.media_parts
        WHERE workspace_id = %s AND asset_id = %s AND epoch = %s
        ORDER BY offset_bytes
        """,
        (workspace_id, asset_id, epoch_number),
    )
    if not parts:
        raise MediaError(409, "no_parts", "No part has been accepted yet.")
    cursor = 0
    lines: list[str] = []
    for part in parts:
        if int(part[1]) != cursor:
            raise MediaError(409, "range_gap", "The ordered parts do not tile the recording.")
        cursor += int(part[2])
        lines.append(f"{int(part[1])}:{int(part[2])}:{part[3]}\n")
    if len(parts) != part_count:
        raise MediaError(409, "count_mismatch", "The declared part count does not match the stored parts.")
    if cursor != total_bytes:
        raise MediaError(409, "size_mismatch", "The declared total does not match the stored bytes.")
    manifest = hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()
    if expected_sha256 is not None and len(expected_sha256) not in (0, 64):
        raise MediaError(422, "invalid_digest", "Send a SHA-256 hex digest or omit it.")
    updated = await _one(
        connection,
        """
        UPDATE app.recording_epochs
        SET state = 'sealed', total_bytes = %s, part_count = %s, index_revision = %s,
            manifest_sha256 = %s, source_sha256 = %s, closed_at = now()
        WHERE workspace_id = %s AND asset_id = %s AND epoch = %s
        RETURNING epoch, state, total_bytes, part_count, manifest_sha256, source_sha256, probe
        """,
        (
            total_bytes,
            part_count,
            index_revision,
            manifest,
            expected_sha256 or None,
            workspace_id,
            asset_id,
            epoch_number,
        ),
    )
    if updated is None:  # pragma: no cover
        raise MediaError(404, "epoch_not_found", "Open the epoch before closing it.")
    return EpochView(updated[0], updated[1], updated[2], updated[3], updated[4], updated[5], updated[6])


async def complete(
    connection: AsyncConnection,
    settings: Any,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    epoch_number: int,
) -> Completion:
    """Reconstruct the file, hash it, and separate verified media from accepted bytes."""
    _require_builder(await _role(connection, workspace_id, user_id))
    row = await _asset_row(connection, workspace_id, asset_id)
    if row is None:
        raise MediaError(404, "not_found", "Recording not found.")
    if str(row[10]) != str(user_id):
        raise MediaError(403, "session_owner_only", "Only the uploader may complete this recording.")
    if epoch_number != 1:
        raise MediaError(409, "generation_unsupported", "This build supports one epoch per recording.")
    epoch = await _one(
        connection,
        """
        SELECT state, total_bytes, manifest_sha256, source_sha256, probe
        FROM app.recording_epochs
        WHERE workspace_id = %s AND asset_id = %s AND epoch = %s
        """,
        (workspace_id, asset_id, epoch_number),
    )
    if epoch is None:
        raise MediaError(404, "epoch_not_found", "Close the epoch before completing it.")
    if epoch[0] == "verified" and row[5] is not None and row[6] is not None:
        return Completion(
            asset_id=asset_id,
            epoch=epoch_number,
            verified_bytes=int(row[5]),
            sha256=str(row[6]),
            manifest_sha256=str(epoch[2]),
            probe=epoch[4],
            file_name="source.bin",
        )
    if epoch[0] != "sealed":
        raise MediaError(409, "epoch_not_sealed", "Close the epoch before completing it.")

    parts = await _all(
        connection,
        """
        SELECT ordinal, offset_bytes, length_bytes, sha256
        FROM app.media_parts
        WHERE workspace_id = %s AND asset_id = %s AND epoch = %s
        ORDER BY offset_bytes
        """,
        (workspace_id, asset_id, epoch_number),
    )
    directory = asset_directory(settings, row[4]) / f"epoch-{epoch_number}"
    staged = directory / "source.bin.part"
    final = directory / "source.bin"
    digest = hashlib.sha256()
    written = 0
    with staged.open("wb") as output:
        for part in parts:
            piece = directory / f"{int(part[0]):06d}.part"
            if not piece.exists():
                raise MediaError(409, "part_missing", "A stored part is missing on disk.")
            chunk = piece.read_bytes()
            digest.update(chunk)
            output.write(chunk)
            written += int(part[2])
        output.flush()
        os.fsync(output.fileno())
    os.replace(staged, final)
    actual = digest.hexdigest()
    if written != int(epoch[1] or 0) or int(epoch[1] or 0) != int(row[2]):
        raise MediaError(409, "size_mismatch", "The reconstructed size does not match the declared size.")
    if epoch[3] is not None and actual != epoch[3]:
        await connection.execute(
            """
            UPDATE app.recording_epochs SET state = 'failed'
            WHERE workspace_id = %s AND asset_id = %s AND epoch = %s
            """,
            (workspace_id, asset_id, epoch_number),
        )
        await connection.execute(
            "UPDATE app.assets SET state = 'failed', updated_at = now() WHERE workspace_id = %s AND id = %s",
            (workspace_id, asset_id),
        )
        final.unlink(missing_ok=True)
        raise MediaError(409, "source_hash_mismatch", "The reconstructed file does not match the expected hash.")

    probe = probe_file(final, str(getattr(settings, "ffprobe_path", "ffprobe")))
    await connection.execute(
        """
        UPDATE app.recording_epochs SET state = 'verified', probe = %s
        WHERE workspace_id = %s AND asset_id = %s AND epoch = %s
        """,
        (Jsonb(probe), workspace_id, asset_id, epoch_number),
    )
    await connection.execute(
        """
        UPDATE app.assets SET state = 'verified', verified_bytes = %s, sha256 = %s, updated_at = now()
        WHERE workspace_id = %s AND id = %s
        """,
        (written, actual, workspace_id, asset_id),
    )
    await connection.execute(
        """
        UPDATE app.upload_sessions SET state = 'closed', closed_at = now(), revision = revision + 1
        WHERE workspace_id = %s AND asset_id = %s
        """,
        (workspace_id, asset_id),
    )
    # Fence completion against expiry. An active reservation moves its remaining
    # reserved bytes into used exactly once; an already-expired one was settled by
    # the sweeper, so those bytes must not be counted a second time.
    await capacity.lock_volumes(connection)
    try:
        settlement = await capacity.commit_settlement(connection, asset_id=asset_id)
    except capacity.CapacityRefused as exc:
        raise MediaError(exc.status_code, exc.code, exc.message) from exc
    if settlement.state == "active" and settlement.reserved_bytes > 0:
        await connection.execute(
            """
            UPDATE app.storage_usage
            SET reserved_bytes = GREATEST(reserved_bytes - %s, 0),
                used_bytes = used_bytes + %s,
                updated_at = now()
            WHERE volume = %s
            """,
            (settlement.reserved_bytes, settlement.reserved_bytes, VOLUME),
        )
    return Completion(
        asset_id=asset_id,
        epoch=epoch_number,
        verified_bytes=written,
        sha256=actual,
        manifest_sha256=str(epoch[2]),
        probe=probe,
        file_name="source.bin",
    )
