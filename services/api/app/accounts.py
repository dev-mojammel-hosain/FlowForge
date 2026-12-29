"""Account commands over the tenant schema.

Every function runs inside `Database.request()`, so the caller is
`flowforge_api` with transaction-local identity and row level security applies.
A revoked session row is never deleted or reopened: the fence is the row itself.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from psycopg import AsyncConnection, AsyncCursor
from psycopg.types.json import Jsonb

from .auth import Identity

ADMIN_ROLES = frozenset({"owner", "admin"})


class SessionRevoked(Exception):
    """The token's application session was revoked; replay cannot reopen it."""


class SessionExpired(Exception):
    """The application session reached its idle or absolute lifetime; it is terminal."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"session expired: {reason}")
        self.reason = reason


class StepUpRequired(Exception):
    """No verified reauthentication within the step-up window."""


class SessionUnknown(Exception):
    """No session row belongs to this user and session id."""


class WorkspaceMissing(Exception):
    """Neutral 404: missing, foreign or invisible to this identity."""


class RoleForbidden(Exception):
    """The caller is a member but lacks the role the command needs."""


class VersionConflict(Exception):
    """The caller's precondition no longer matches the current revision."""

    def __init__(self, current_version: int) -> None:
        super().__init__(f"current version is {current_version}")
        self.current_version = current_version


@dataclass(frozen=True)
class SessionState:
    session_id: uuid.UUID
    user_id: uuid.UUID
    status: str
    first_seen_at: datetime
    last_seen_at: datetime
    last_activity_at: datetime
    step_up_at: datetime | None
    revoked_at: datetime | None
    expired_at: datetime | None
    expire_reason: str | None


SESSION_COLUMNS = (
    "session_id, user_id, first_seen_at, last_seen_at, last_activity_at, "
    "step_up_at, revoked_at, expired_at, expire_reason"
)


@dataclass(frozen=True)
class MembershipView:
    workspace_id: uuid.UUID
    name: str
    timezone: str
    kind: str
    role: str
    status: str
    version: int


@dataclass(frozen=True)
class WorkspaceView:
    id: uuid.UUID
    name: str
    timezone: str
    kind: str
    status: str
    version: int
    updated_at: datetime
    role: str


@dataclass(frozen=True)
class CreatedWorkspace:
    workspace: WorkspaceView
    created: bool


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


def _session_state(row: tuple) -> SessionState:
    if row[6] is not None:
        status = "revoked"
    elif row[7] is not None:
        status = "expired"
    else:
        status = "active"
    return SessionState(
        session_id=row[0],
        user_id=row[1],
        status=status,
        first_seen_at=row[2],
        last_seen_at=row[3],
        last_activity_at=row[4],
        step_up_at=row[5],
        revoked_at=row[6],
        expired_at=row[7],
        expire_reason=row[8],
    )


async def _expire_if_due(
    connection: AsyncConnection,
    identity: Identity,
    *,
    idle_seconds: int,
    absolute_seconds: int,
) -> str | None:
    """Atomically make an over-age session terminal and return why."""
    row = await _one(
        connection,
        """
        UPDATE app.session_controls
           SET expired_at = now(),
               expire_reason = CASE
                 WHEN now() >= first_seen_at + make_interval(secs => %s) THEN 'absolute'
                 ELSE 'idle'
               END,
               version = version + 1,
               updated_at = now()
         WHERE session_id = %s
           AND user_id = %s
           AND revoked_at IS NULL
           AND expired_at IS NULL
           AND (
             now() >= first_seen_at + make_interval(secs => %s)
             OR now() >= last_activity_at + make_interval(secs => %s)
           )
        RETURNING expire_reason
        """,
        (
            absolute_seconds,
            identity.session_id,
            identity.user_id,
            absolute_seconds,
            idle_seconds,
        ),
    )
    return str(row[0]) if row is not None else None


async def touch_session(
    connection: AsyncConnection,
    identity: Identity,
    *,
    activity: bool = False,
    idle_seconds: int = 1800,
    absolute_seconds: int = 43200,
) -> SessionState:
    """Create on first verified auth or advance one live session atomically.

    `first_seen_at` is the absolute anchor and never moves. `last_activity_at`
    moves only when `activity` is true (a real user action); a read, poll, token
    refresh, stream or repeated open touches `last_seen_at` only. Expiry is decided
    with server time in the same statement, and an over-age session becomes
    terminal so replay cannot reopen it.
    """
    for _attempt in range(2):
        row = await _one(
            connection,
            f"""
            INSERT INTO app.session_controls
              (session_id, user_id, first_seen_at, last_seen_at, last_activity_at)
            VALUES (%s, %s, now(), now(), now())
            ON CONFLICT (session_id) DO UPDATE
              SET last_seen_at = now(),
                  last_activity_at = CASE
                    WHEN %s THEN now()
                    ELSE app.session_controls.last_activity_at
                  END,
                  version = app.session_controls.version + 1,
                  updated_at = now()
              WHERE app.session_controls.user_id = excluded.user_id
                AND app.session_controls.revoked_at IS NULL
                AND app.session_controls.expired_at IS NULL
                AND now() < app.session_controls.first_seen_at + make_interval(secs => %s)
                AND now() < app.session_controls.last_activity_at + make_interval(secs => %s)
            RETURNING {SESSION_COLUMNS}
            """,
            (identity.session_id, identity.user_id, activity, absolute_seconds, idle_seconds),
        )
        if row is not None:
            return _session_state(row)
        reason = await _expire_if_due(
            connection, identity, idle_seconds=idle_seconds, absolute_seconds=absolute_seconds
        )
        if reason is not None:
            raise SessionExpired(reason)
        existing = await _one(
            connection,
            f"SELECT {SESSION_COLUMNS} FROM app.session_controls WHERE session_id = %s AND user_id = %s",
            (identity.session_id, identity.user_id),
        )
        if existing is None:
            raise SessionUnknown()
        if existing[6] is not None:
            raise SessionRevoked()
        if existing[7] is not None:
            raise SessionExpired(str(existing[8] or "idle"))
        # Active and still inside both windows: another request moved the anchors
        # between the statements, so one retry re-evaluates against server time.
    raise SessionUnknown()  # pragma: no cover - a live row is found on retry


async def revoke_session(connection: AsyncConnection, identity: Identity) -> SessionState:
    """Persist the fence; revoking twice is idempotent and never reopens."""
    row = await _one(
        connection,
        f"""
        INSERT INTO app.session_controls (session_id, user_id, revoked_at)
        VALUES (%s, %s, now())
        ON CONFLICT (session_id) DO UPDATE
          SET revoked_at = coalesce(app.session_controls.revoked_at, now()),
              last_seen_at = now(),
              version = app.session_controls.version + 1,
              updated_at = now()
          WHERE app.session_controls.user_id = excluded.user_id
        RETURNING {SESSION_COLUMNS}
        """,
        (identity.session_id, identity.user_id),
    )
    if row is None:
        raise SessionUnknown()
    return _session_state(row)


async def session_valid(
    connection: AsyncConnection,
    identity: Identity,
    *,
    idle_seconds: int,
    absolute_seconds: int,
) -> bool:
    """Server-time check for long-lived reads: revoked, expired or over-age is false."""
    row = await _one(
        connection,
        """
        SELECT revoked_at IS NULL
           AND expired_at IS NULL
           AND now() < first_seen_at + make_interval(secs => %s)
           AND now() < last_activity_at + make_interval(secs => %s)
        FROM app.session_controls
        WHERE session_id = %s AND user_id = %s
        """,
        (absolute_seconds, idle_seconds, identity.session_id, identity.user_id),
    )
    return bool(row[0]) if row is not None else False


async def require_step_up(
    connection: AsyncConnection, identity: Identity, *, step_up_seconds: int
) -> datetime:
    """Return the fresh step-up time or refuse; a refreshed token is not step-up."""
    row = await _one(
        connection,
        """
        SELECT step_up_at,
               coalesce(step_up_at is not null
                        and now() < step_up_at + make_interval(secs => %s), false)
        FROM app.session_controls
        WHERE session_id = %s
          AND user_id = %s
          AND revoked_at IS NULL
          AND expired_at IS NULL
        """,
        (step_up_seconds, identity.session_id, identity.user_id),
    )
    if row is None:
        raise SessionUnknown()
    if not row[1]:
        raise StepUpRequired()
    return row[0]


async def record_step_up(connection: AsyncConnection, identity: Identity) -> SessionState:
    """Stamp step-up after a verifier confirmed reauthentication, never on refresh."""
    row = await _one(
        connection,
        f"""
        UPDATE app.session_controls
           SET step_up_at = now(),
               updated_at = now(),
               version = version + 1
         WHERE session_id = %s
           AND user_id = %s
           AND revoked_at IS NULL
           AND expired_at IS NULL
        RETURNING {SESSION_COLUMNS}
        """,
        (identity.session_id, identity.user_id),
    )
    if row is None:
        existing = await _one(
            connection,
            f"SELECT {SESSION_COLUMNS} FROM app.session_controls WHERE session_id = %s AND user_id = %s",
            (identity.session_id, identity.user_id),
        )
        if existing is None:
            raise SessionUnknown()
        if existing[6] is not None:
            raise SessionRevoked()
        raise SessionExpired(str(existing[8] or "idle"))
    return _session_state(row)


async def list_memberships(connection: AsyncConnection) -> list[MembershipView]:
    rows = await _all(
        connection,
        """
        SELECT workspace_id, name, timezone, kind, role, status, version
        FROM app.current_user_workspaces()
        """,
    )
    return [MembershipView(*row) for row in rows]


async def _membership_role(
    connection: AsyncConnection, workspace_id: uuid.UUID, user_id: uuid.UUID
) -> str | None:
    row = await _one(
        connection,
        """
        SELECT role FROM app.memberships
        WHERE workspace_id = %s AND user_id = %s AND status = 'active'
        """,
        (workspace_id, user_id),
    )
    return None if row is None else str(row[0])


async def _workspace_row(connection: AsyncConnection, workspace_id: uuid.UUID) -> tuple | None:
    return await _one(
        connection,
        """
        SELECT id, name, timezone, kind, status, version, updated_at
        FROM app.workspaces WHERE id = %s
        """,
        (workspace_id,),
    )


def _workspace_view(row: tuple, role: str) -> WorkspaceView:
    return WorkspaceView(
        id=row[0],
        name=row[1],
        timezone=row[2],
        kind=row[3],
        status=row[4],
        version=row[5],
        updated_at=row[6],
        role=role,
    )


async def get_workspace(
    connection: AsyncConnection, user_id: uuid.UUID, workspace_id: uuid.UUID
) -> WorkspaceView:
    """Member read. Membership is resolved before any workspace row is read."""
    role = await _membership_role(connection, workspace_id, user_id)
    if role is None:
        raise WorkspaceMissing()
    row = await _workspace_row(connection, workspace_id)
    if row is None:
        raise WorkspaceMissing()
    return _workspace_view(row, role)


async def _append_workspace_event(
    connection: AsyncConnection,
    workspace_id: uuid.UUID,
    sequence: int,
    data: dict[str, object],
) -> None:
    event = await _one(
        connection,
        """
        INSERT INTO app.events (workspace_id, aggregate_type, aggregate_id, aggregate_sequence, data)
        VALUES (%s, 'workspace', %s, %s, %s)
        RETURNING id
        """,
        (workspace_id, workspace_id, sequence, Jsonb(data)),
    )
    if event is None:  # pragma: no cover - the insert either returns a row or raises
        raise RuntimeError("workspace event was not stored")
    await connection.execute(
        """
        INSERT INTO app.outbox (workspace_id, event_id, destination, payload)
        VALUES (%s, %s, 'local', %s)
        """,
        (workspace_id, event[0], Jsonb(data)),
    )


async def open_personal_workspace(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    name: str,
    timezone: str,
) -> CreatedWorkspace:
    """Create the owner's personal workspace once, even under a racing first use.

    The advisory lock serializes first sign-in per user; the partial unique index
    is the invariant behind it. A replay returns the existing workspace instead
    of creating a second one or a second event.
    """
    await connection.execute(
        "SELECT pg_advisory_xact_lock(hashtext(%s))",
        (f"flowforge:personal-workspace:{user_id}",),
    )
    existing = await _one(
        connection,
        """
        SELECT id, name, timezone, kind, status, version, updated_at
        FROM app.workspaces
        WHERE owner_user_id = %s AND kind = 'personal' AND status = 'active'
        """,
        (user_id,),
    )
    if existing is not None:
        workspace_id = existing[0]
        await connection.execute(
            "SELECT app.set_request_identity(%s::uuid, %s::uuid)",
            (workspace_id, user_id),
        )
        role = await _membership_role(connection, workspace_id, user_id)
        if role is None:
            await connection.execute(
                "INSERT INTO app.memberships (workspace_id, user_id, role) VALUES (%s, %s, 'owner')",
                (workspace_id, user_id),
            )
            role = "owner"
        return CreatedWorkspace(workspace=_workspace_view(existing, role), created=False)

    workspace_id = uuid.uuid4()
    await connection.execute(
        """
        INSERT INTO app.workspaces (id, name, timezone, kind, owner_user_id)
        VALUES (%s, %s, %s, 'personal', %s)
        """,
        (workspace_id, name, timezone, user_id),
    )
    await connection.execute(
        "SELECT app.set_request_identity(%s::uuid, %s::uuid)",
        (workspace_id, user_id),
    )
    await connection.execute(
        "INSERT INTO app.memberships (workspace_id, user_id, role) VALUES (%s, %s, 'owner')",
        (workspace_id, user_id),
    )
    await _append_workspace_event(
        connection,
        workspace_id,
        1,
        {"name": name, "timezone": timezone, "kind": "personal", "version": 1},
    )
    row = await _workspace_row(connection, workspace_id)
    if row is None:  # pragma: no cover - the insert above guarantees the row
        raise RuntimeError("workspace was not stored")
    return CreatedWorkspace(workspace=_workspace_view(row, "owner"), created=True)


async def patch_workspace(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    *,
    name: str | None,
    timezone: str | None,
    expected_version: int,
) -> WorkspaceView:
    """Revisioned admin edit with an ordered event and outbox row in the same commit."""
    role = await _membership_role(connection, workspace_id, user_id)
    if role is None:
        raise WorkspaceMissing()
    if role not in ADMIN_ROLES:
        raise RoleForbidden()
    current = await _workspace_row(connection, workspace_id)
    if current is None:
        raise WorkspaceMissing()
    if current[5] != expected_version:
        raise VersionConflict(int(current[5]))
    next_name = name if name is not None else current[1]
    next_timezone = timezone if timezone is not None else current[2]
    row = await _one(
        connection,
        """
        UPDATE app.workspaces
        SET name = %s, timezone = %s, version = version + 1
        WHERE id = %s AND version = %s
        RETURNING id, name, timezone, kind, status, version, updated_at
        """,
        (next_name, next_timezone, workspace_id, expected_version),
    )
    if row is None:
        fresh = await _workspace_row(connection, workspace_id)
        if fresh is None:
            raise WorkspaceMissing()
        raise VersionConflict(int(fresh[5]))
    await _append_workspace_event(
        connection,
        workspace_id,
        int(row[5]),
        {"name": row[1], "timezone": row[2], "kind": row[3], "version": int(row[5])},
    )
    return _workspace_view(row, role)
