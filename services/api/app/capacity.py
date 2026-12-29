"""Capacity domains, floors and the reservation lifecycle (R02).

Admission answers two separate questions. The configured quota says how many
logical bytes may be reserved; the physical disk says how many bytes can still be
materialized without eating the floors that keep capture, scratch work and
Postgres alive. Volumes that share a physical device are measured once and their
floors are summed once; a database volume on its own device must keep its own
floor, and an unavailable measurement refuses admission instead of guessing.

A reservation lives for six hours of database time. An accepted part renews it.
An expired reservation is settled by a bounded sweeper that releases only its
unspent remainder, moves already-materialized orphan bytes into `used_bytes` for
later reconciliation, and never deletes a source file. Reacquiring capacity after
an expiry increments `fence_generation`, so a late writer cannot commit against
capacity it no longer holds.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable
from uuid import UUID

from psycopg import AsyncConnection, AsyncCursor

MIB = 1024 * 1024
GIB = 1024 * MIB
MEDIA_FLOOR_MIN_BYTES = 512 * MIB
DATABASE_FLOOR_MIN_BYTES = 2 * GIB
MEDIA_FLOOR_SECONDS = 120
RESERVATION_TTL = timedelta(hours=6)
GROWTH_MIN_SAMPLES = 2
GROWTH_MIN_SPAN_SECONDS = 30
MAX_BYTES = 2**63 - 1
MEDIA_VOLUME = "local"

FreeSpace = Callable[[Path], int]


class CapacityRefused(Exception):
    """A refused admission or settlement with a stable code and status."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def checked_int(value: object, *, name: str, minimum: int = 0) -> int:
    """Return an exact integer byte count; refuse floats, booleans and negatives."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer byte count")
    if value < minimum or value > MAX_BYTES:
        raise ValueError(f"{name} must be between {minimum} and {MAX_BYTES}")
    return value


def ceil_div(numerator: int, denominator: int) -> int:
    return -(-numerator // denominator)


def media_floor_bytes(reserve_bytes: int, rate_bytes_per_second: int) -> int:
    """max(512 MiB, configured reserve, two minutes at the conservative rate)."""
    growth = ceil_div(MEDIA_FLOOR_SECONDS * checked_int(rate_bytes_per_second, name="rate"), 1)
    return max(MEDIA_FLOOR_MIN_BYTES, checked_int(reserve_bytes, name="media reserve"), growth)


def database_floor_bytes(reserve_bytes: int) -> int:
    """max(configured database reserve, the stated 2 GiB floor)."""
    return max(DATABASE_FLOOR_MIN_BYTES, checked_int(reserve_bytes, name="database reserve"))


def measured_free_bytes(path: Path) -> int:
    return int(shutil.disk_usage(path).free)


def measurement_path(path: Path) -> Path:
    """The nearest existing ancestor: the free space of that filesystem is real."""
    candidate = path
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    return candidate


@dataclass(frozen=True)
class VolumeState:
    volume: str
    physical_device: str
    workload: str
    usable_bytes: int
    reserved_bytes: int
    used_bytes: int
    unwritten_bytes: int
    floor_bytes: int


@dataclass(frozen=True)
class DomainState:
    physical_device: str
    volumes: tuple[str, ...]
    free_bytes: int | None
    measured_from: str | None
    required_floor_bytes: int
    scratch_reserved_bytes: int
    unwritten_commitments: int

    def required_with(self, requested_bytes: int) -> int:
        return (
            self.unwritten_commitments
            + self.scratch_reserved_bytes
            + self.required_floor_bytes
            + requested_bytes
        )


@dataclass(frozen=True)
class CapacityState:
    volumes: tuple[VolumeState, ...]
    domains: tuple[DomainState, ...]
    media_volume: str
    growth_bytes_per_second: int

    def volume(self, volume: str) -> VolumeState:
        for row in self.volumes:
            if row.volume == volume:
                return row
        raise CapacityRefused(503, "volume_missing", "The media volume is not provisioned.")

    def domain_of(self, volume: str) -> DomainState:
        for domain in self.domains:
            if volume in domain.volumes:
                return domain
        raise CapacityRefused(503, "volume_missing", "The media volume is not provisioned.")


@dataclass(frozen=True)
class ReservationHandle:
    fence_generation: int
    reserved_bytes: int
    reacquired: bool


@dataclass(frozen=True)
class SweepResult:
    expired_count: int
    released_bytes: int
    materialized_bytes: int


@dataclass(frozen=True)
class CommitResult:
    state: str
    reserved_bytes: int


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


async def lock_volumes(connection: AsyncConnection) -> None:
    """Transaction-scoped advisory locks, taken in volume order, one per volume."""
    await connection.execute(
        "SELECT pg_advisory_xact_lock(hashtext('flowforge:volume:' || id)) FROM app.volumes ORDER BY id"
    )


async def growth_bytes_per_second(connection: AsyncConnection, settings: Any) -> int:
    """max(configured rate, measured recent output) once enough samples exist.

    A quick burst is not evidence of sustained capture growth, so the configured
    conservative rate stands until at least two parts span the minimum window.
    """
    configured = checked_int(
        int(getattr(settings, "capacity_growth_bytes_per_second", 8 * MIB)),
        name="capacity growth rate",
        minimum=1,
    )
    window = checked_int(
        int(getattr(settings, "capacity_growth_window_seconds", 600)),
        name="capacity growth window",
        minimum=GROWTH_MIN_SPAN_SECONDS,
    )
    row = await _one(
        connection,
        """
        SELECT count(*), COALESCE(sum(length_bytes), 0),
               COALESCE(EXTRACT(EPOCH FROM (max(created_at) - min(created_at))), 0)
        FROM app.media_parts
        WHERE created_at >= now() - make_interval(secs => %s)
        """,
        (window,),
    )
    if row is None:  # pragma: no cover - an aggregate always returns one row
        return configured
    samples = int(row[0])
    total = checked_int(int(row[1]), name="measured bytes")
    span = float(row[2])
    if samples < GROWTH_MIN_SAMPLES or span < GROWTH_MIN_SPAN_SECONDS:
        return configured
    measured = ceil_div(total, max(int(span), 1))
    return max(configured, measured)


async def inspect(
    connection: AsyncConnection,
    settings: Any,
    *,
    measure: FreeSpace | None = None,
) -> CapacityState:
    """Read volume facts, resolve physical domains and compute the floors."""
    rows = await _all(
        connection,
        """
        SELECT v.id, v.physical_device, v.workload, v.usable_reserve_bytes,
               COALESCE(u.usable_bytes, 0), COALESCE(u.reserved_bytes, 0), COALESCE(u.used_bytes, 0)
        FROM app.volumes v
        LEFT JOIN app.storage_usage u ON u.volume = v.id
        ORDER BY v.id
        """,
    )
    if not rows:
        raise CapacityRefused(503, "volume_missing", "The media volume is not provisioned.")
    rate = await growth_bytes_per_second(connection, settings)
    settings_media_floor = checked_int(
        int(getattr(settings, "media_reserve_bytes", MEDIA_FLOOR_MIN_BYTES)), name="media reserve"
    )
    settings_database_floor = checked_int(
        int(getattr(settings, "database_reserve_bytes", DATABASE_FLOOR_MIN_BYTES)),
        name="database reserve",
    )
    volumes: list[VolumeState] = []
    for row in rows:
        volume = str(row[0])
        workload = str(row[2])
        reserve = int(row[3])
        commitments = await _one(
            connection,
            "SELECT reserved_bytes, materialized_bytes FROM app.capacity_commitments(%s)",
            (volume,),
        )
        reserved = checked_int(int(commitments[0]), name="reserved bytes") if commitments else 0
        materialized = checked_int(int(commitments[1]), name="materialized bytes") if commitments else 0
        if workload == "media":
            floor = max(media_floor_bytes(reserve, rate), settings_media_floor)
        elif workload == "database":
            floor = max(database_floor_bytes(reserve), settings_database_floor)
        else:
            floor = 0
        volumes.append(
            VolumeState(
                volume=volume,
                physical_device=str(row[1]),
                workload=workload,
                usable_bytes=checked_int(int(row[4]), name="usable bytes"),
                reserved_bytes=reserved,
                used_bytes=checked_int(int(row[6]), name="used bytes"),
                unwritten_bytes=max(reserved - materialized, 0),
                floor_bytes=floor,
            )
        )

    media = next((row for row in volumes if row.workload == "media"), None)
    if media is None:
        raise CapacityRefused(503, "volume_missing", "The media volume is not provisioned.")
    root = Path(str(settings.media_root)).expanduser().resolve()
    path = measurement_path(root)
    measurer = measure or measured_free_bytes
    measured: int | None
    try:
        measured = checked_int(measurer(path), name="physical free bytes")
    except (OSError, ValueError):
        measured = None

    domains: list[DomainState] = []
    for device in sorted({row.physical_device for row in volumes}):
        members = [row for row in volumes if row.physical_device == device]
        has_media = any(row.workload == "media" for row in members)
        domains.append(
            DomainState(
                physical_device=device,
                volumes=tuple(row.volume for row in members),
                free_bytes=measured if has_media else None,
                measured_from=str(path) if has_media else None,
                required_floor_bytes=sum(row.floor_bytes for row in members),
                scratch_reserved_bytes=sum(
                    row.reserved_bytes for row in members if row.workload == "scratch"
                ),
                unwritten_commitments=sum(row.unwritten_bytes for row in members),
            )
        )
    return CapacityState(
        volumes=tuple(volumes),
        domains=tuple(domains),
        media_volume=media.volume,
        growth_bytes_per_second=rate,
    )


def assert_quota(state: CapacityState, requested_bytes: int) -> None:
    media = state.volume(state.media_volume)
    requested = checked_int(requested_bytes, name="requested bytes", minimum=1)
    if media.used_bytes + media.reserved_bytes + requested > media.usable_bytes:
        raise CapacityRefused(
            507,
            "insufficient_space",
            "Not enough space for that recording. Free room or choose a smaller file; nothing was created.",
        )


def assert_physical(state: CapacityState, *, requested_bytes: int) -> None:
    """physical_free >= unwritten commitments + requested + scratch + floors."""
    requested = checked_int(requested_bytes, name="requested bytes")
    for domain in state.domains:
        required = domain.required_with(requested if state.media_volume in domain.volumes else 0)
        if required <= 0:
            continue
        if domain.free_bytes is None:
            raise CapacityRefused(
                507,
                "capacity_unmeasured",
                "The free space for this storage domain is not measurable, so admission is refused; "
                "nothing was created.",
            )
        if domain.free_bytes < required:
            raise CapacityRefused(
                507,
                "insufficient_disk",
                "The local disk is full for this recording. Nothing was created; free space and retry.",
            )


async def admit(
    connection: AsyncConnection,
    settings: Any,
    *,
    requested_bytes: int,
    measure: FreeSpace | None = None,
) -> CapacityState:
    """Lock the volumes, reclaim stale capacity and prove both inequalities.

    The caller still owns the transaction: the advisory locks taken here hold
    until it commits or rolls back, so the reservation that is written next
    cannot be invalidated by a competing writer.
    """
    await lock_volumes(connection)
    await sweep_expired(connection, settings)
    state = await inspect(connection, settings, measure=measure)
    assert_quota(state, requested_bytes)
    assert_physical(state, requested_bytes=requested_bytes)
    return state


async def reserve(
    connection: AsyncConnection,
    *,
    workspace_id: UUID,
    asset_id: UUID,
    user_id: UUID,
    requested_bytes: int,
    volume: str = MEDIA_VOLUME,
    fence_generation: int = 1,
) -> None:
    reserved = checked_int(requested_bytes, name="reserved bytes", minimum=1)
    await connection.execute(
        """
        INSERT INTO app.capacity_reservations
          (workspace_id, asset_id, volume, reserved_bytes, owner_user_id, expires_at, fence_generation)
        VALUES (%s, %s, %s, %s, %s, now() + %s, %s)
        """,
        (workspace_id, asset_id, volume, reserved, user_id, RESERVATION_TTL, fence_generation),
    )
    await connection.execute(
        "UPDATE app.storage_usage SET reserved_bytes = reserved_bytes + %s, updated_at = now() WHERE volume = %s",
        (reserved, volume),
    )


async def _materialized(connection: AsyncConnection, workspace_id: UUID, asset_id: UUID) -> int:
    row = await _one(
        connection,
        "SELECT COALESCE(sum(length_bytes), 0) FROM app.media_parts WHERE workspace_id = %s AND asset_id = %s",
        (workspace_id, asset_id),
    )
    return checked_int(int(row[0]), name="materialized bytes") if row else 0


async def _settle_row(
    connection: AsyncConnection, row: tuple, workspace_id: UUID, asset_id: UUID
) -> tuple[int, int]:
    """Expire one active reservation once; return (spent, released).

    `declared - reserved` is what an earlier settlement already moved to used, so
    only the newly materialized bytes are credited this time.
    """
    reservation_id, reserved = row[0], checked_int(int(row[1]), name="reserved bytes")
    materialized = await _materialized(connection, workspace_id, asset_id)
    asset = await _one(
        connection,
        "SELECT declared_bytes FROM app.assets WHERE workspace_id = %s AND id = %s",
        (workspace_id, asset_id),
    )
    declared = checked_int(int(asset[0]), name="declared bytes", minimum=1) if asset else reserved
    already_used = max(declared - reserved, 0)
    newly_materialized = max(materialized - already_used, 0)
    spent = min(newly_materialized, reserved)
    released = reserved - spent
    updated = await _one(
        connection,
        "UPDATE app.capacity_reservations SET state = 'expired', updated_at = now() "
        "WHERE id = %s AND state = 'active' RETURNING id",
        (reservation_id,),
    )
    if updated is not None:
        await connection.execute(
            """
            UPDATE app.storage_usage
            SET reserved_bytes = GREATEST(reserved_bytes - %s, 0),
                used_bytes = used_bytes + %s,
                updated_at = now()
            WHERE volume = %s
            """,
            (reserved, spent, row[2]),
        )
    return spent, released


async def ensure_active(
    connection: AsyncConnection,
    settings: Any,
    *,
    workspace_id: UUID,
    asset_id: UUID,
    user_id: UUID,
    declared_bytes: int,
    measure: FreeSpace | None = None,
) -> ReservationHandle | None:
    """Refresh and renew the reservation, or reacquire it after an expiry.

    Returns None when every declared byte is already materialized, so no new
    capacity is needed. A refusal here writes no bytes.
    """
    await lock_volumes(connection)
    declared = checked_int(declared_bytes, name="declared bytes", minimum=1)
    row = await _one(
        connection,
        """
        SELECT id, reserved_bytes, fence_generation, owner_user_id, volume,
               (expires_at <= now()) AS expired, state
        FROM app.capacity_reservations
        WHERE asset_id = %s
        FOR UPDATE
        """,
        (asset_id,),
    )
    state = await inspect(connection, settings, measure=measure)
    if row is not None and row[6] == "active" and not row[5]:
        assert_physical(state, requested_bytes=0)
        updated = await _one(
            connection,
            "UPDATE app.capacity_reservations SET expires_at = now() + %s, updated_at = now() "
            "WHERE id = %s AND state = 'active' AND fence_generation = %s "
            "RETURNING fence_generation, reserved_bytes",
            (RESERVATION_TTL, row[0], int(row[2])),
        )
        if updated is None:
            raise CapacityRefused(409, "reservation_changed", "The capacity reservation changed; retry the part.")
        return ReservationHandle(int(updated[0]), int(updated[1]), False)

    if row is not None and row[6] == "active" and row[5]:
        await _settle_row(connection, (row[0], row[1], row[4]), workspace_id, asset_id)
        state = await inspect(connection, settings, measure=measure)

    materialized = await _materialized(connection, workspace_id, asset_id)
    remaining = declared - materialized
    if remaining <= 0:
        return None
    assert_quota(state, remaining)
    assert_physical(state, requested_bytes=remaining)
    if row is not None:
        updated = await _one(
            connection,
            """
            UPDATE app.capacity_reservations
            SET state = 'active', reserved_bytes = %s, owner_user_id = %s, volume = %s,
                expires_at = now() + %s, fence_generation = fence_generation + 1, updated_at = now()
            WHERE id = %s
            RETURNING fence_generation
            """,
            (remaining, user_id, MEDIA_VOLUME, RESERVATION_TTL, row[0]),
        )
        if updated is None:  # pragma: no cover - the row was locked above
            raise CapacityRefused(409, "reservation_changed", "The capacity reservation changed; retry the part.")
        generation = int(updated[0])
    else:
        generation = 1
        await connection.execute(
            """
            INSERT INTO app.capacity_reservations
              (workspace_id, asset_id, volume, reserved_bytes, owner_user_id, expires_at, fence_generation)
            VALUES (%s, %s, %s, %s, %s, now() + %s, %s)
            """,
            (workspace_id, asset_id, MEDIA_VOLUME, remaining, user_id, RESERVATION_TTL, generation),
        )
    await connection.execute(
        "UPDATE app.storage_usage SET reserved_bytes = reserved_bytes + %s, updated_at = now() WHERE volume = %s",
        (remaining, MEDIA_VOLUME),
    )
    return ReservationHandle(generation, remaining, True)


async def renew(
    connection: AsyncConnection, *, asset_id: UUID, user_id: UUID, fence_generation: int
) -> bool:
    """Extend one live reservation using database time and its own generation."""
    updated = await _one(
        connection,
        """
        UPDATE app.capacity_reservations
        SET expires_at = now() + %s, updated_at = now()
        WHERE asset_id = %s AND owner_user_id = %s AND state = 'active' AND fence_generation = %s
        RETURNING id
        """,
        (RESERVATION_TTL, asset_id, user_id, fence_generation),
    )
    return updated is not None


async def sweep_expired(
    connection: AsyncConnection, settings: Any, *, limit: int | None = None
) -> SweepResult:
    """Bounded, installation-wide expiry in one definer statement."""
    batch = checked_int(
        int(limit if limit is not None else getattr(settings, "capacity_sweep_batch", 50)),
        name="sweep batch",
        minimum=1,
    )
    row = await _one(
        connection,
        "SELECT expired_count, released_bytes, materialized_bytes FROM app.sweep_expired_reservations(%s)",
        (batch,),
    )
    if row is None:  # pragma: no cover - the function always returns one row
        return SweepResult(0, 0, 0)
    return SweepResult(int(row[0]), int(row[1]), int(row[2]))


async def commit_settlement(
    connection: AsyncConnection, *, asset_id: UUID, fence_generation: int | None = None
) -> CommitResult:
    """Fence completion against expiry and return what is still reserved.

    `active` means the caller moves the returned reserved bytes into used bytes.
    `expired` means a sweeper already accounted the materialized bytes, so the
    caller must not add them again.
    """
    row = await _one(
        connection,
        "SELECT id, state, reserved_bytes, fence_generation FROM app.capacity_reservations "
        "WHERE asset_id = %s FOR UPDATE",
        (asset_id,),
    )
    if row is None:
        raise CapacityRefused(
            409,
            "reservation_missing",
            "This recording no longer holds capacity; re-admit it before completing.",
        )
    if row[1] == "expired":
        return CommitResult("expired", checked_int(int(row[2]), name="reserved bytes"))
    if row[1] != "active":
        raise CapacityRefused(
            409,
            "reservation_inactive",
            "The capacity reservation is not active; re-admit this recording before completing.",
        )
    if fence_generation is not None and int(row[3]) != fence_generation:
        raise CapacityRefused(409, "reservation_generation_changed", "The capacity generation changed; retry.")
    updated = await _one(
        connection,
        """
        UPDATE app.capacity_reservations
        SET state = 'committed', updated_at = now()
        WHERE id = %s AND state = 'active' AND fence_generation = %s
        RETURNING reserved_bytes
        """,
        (row[0], int(row[3])),
    )
    if updated is None:
        raise CapacityRefused(
            409, "reservation_inactive", "The capacity reservation changed while completing; retry."
        )
    return CommitResult("active", int(updated[0]))




