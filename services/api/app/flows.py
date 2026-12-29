"""Tenant-scoped flows, drafts and the resettable sample.

Every function runs inside `Database.request()` with the caller's identity, so RLS
applies as well as the role check here. Drafts stay provisional: the database
forbids `executable = true`, and nothing in this module starts work. Writes are
revisioned with compare-and-set and append one `draft_ops` row in the same
transaction as the change.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from psycopg import AsyncConnection, AsyncCursor
from psycopg.types.json import Jsonb

from . import accounts, ir

BUILDER_ROLES = frozenset({"owner", "admin", "builder"})

SAMPLE_KEY = "invoice-intake"
SAMPLE_NAME = "Invoice intake (sample)"

# Strictly shaped, synthetic fixtures. No customer data, no executable effect.
SAMPLE_GRAPH: dict[str, Any] = {
    "nodes": [
        {
            "id": "n1",
            "kind": "trigger",
            "label": "Invoice received",
            "data": {"source": "sample"},
        },
        {
            "id": "n2",
            "kind": "decision",
            "label": "Total at least $1,000?",
            "data": {"comparator": "gte", "field": "total_minor", "value": 100000},
        },
        {
            "id": "n3",
            "kind": "action",
            "label": "Route for approval",
            "data": {"destination": "approval-queue"},
        },
    ],
    "edges": [
        {"id": "e1", "from": "n1", "to": "n2", "branch": None},
        {"id": "e2", "from": "n2", "to": "n3", "branch": "true"},
    ],
}
SAMPLE_LAYOUT: dict[str, Any] = {
    "positions": {"n1": {"x": 0, "y": 0}, "n2": {"x": 240, "y": 0}, "n3": {"x": 480, "y": 0}}
}


class FlowMissing(Exception):
    """Neutral 404 for a missing or foreign flow."""


class DraftMissing(Exception):
    """Neutral 404 for a missing or foreign draft."""


class DraftConflict(Exception):
    """The draft moved on; the caller's revision is stale."""

    def __init__(self, current_revision: int) -> None:
        super().__init__(f"current revision is {current_revision}")
        self.current_revision = current_revision


class ProjectionConflict(Exception):
    """An immutable projection already exists for this draft revision with another identity."""


@dataclass(frozen=True)
class ProjectionView:
    id: uuid.UUID
    workflow_identity: str
    decision_identity: str
    created_at: datetime



class FlowConflict(Exception):
    """The flow moved on; the caller's version is stale."""

    def __init__(self, current_version: int) -> None:
        super().__init__(f"current version is {current_version}")
        self.current_version = current_version


@dataclass(frozen=True)
class FlowView:
    id: uuid.UUID
    name: str
    tags: tuple[str, ...]
    lifecycle: str
    source_kind: str
    sample: bool
    version: int
    updated_at: datetime
    draft_revision: int
    draft_status: str


@dataclass(frozen=True)
class DraftView:
    flow_id: uuid.UUID
    revision: int
    graph: dict[str, Any]
    layout: dict[str, Any]
    validation: list[Any]
    status: str
    executable: bool
    updated_at: datetime


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


def _require_builder(role: str | None) -> None:
    if role is None:
        raise accounts.WorkspaceMissing()
    if role not in BUILDER_ROLES:
        raise accounts.RoleForbidden()


async def _role(connection: AsyncConnection, workspace_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    return await accounts._membership_role(connection, workspace_id, user_id)


def _flow_view(row: tuple) -> FlowView:
    return FlowView(
        id=row[0],
        name=row[1],
        tags=tuple(row[2]),
        lifecycle=row[3],
        source_kind=row[4],
        sample=row[5] is not None,
        version=int(row[6]),
        updated_at=row[7],
        draft_revision=int(row[8]),
        draft_status=row[9],
    )


def _draft_view(row: tuple) -> DraftView:
    return DraftView(
        flow_id=row[0],
        revision=int(row[1]),
        graph=row[2],
        layout=row[3],
        validation=list(row[4]),
        status=row[5],
        executable=bool(row[6]),
        updated_at=row[7],
    )


FLOW_SELECT = """
SELECT f.id, f.name, f.tags, f.lifecycle, f.source_kind, f.source_sample_key,
       f.version, f.updated_at, d.revision, d.status
FROM app.flows f
JOIN app.drafts d ON d.flow_id = f.id
WHERE f.workspace_id = %s
"""


async def list_flows(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    *,
    search: str | None,
) -> list[FlowView]:
    """Member read. A name search is a bounded prefix/contains match."""
    if await _role(connection, workspace_id, user_id) is None:
        raise accounts.WorkspaceMissing()
    needle = (search or "").strip()
    if needle == "":
        rows = await _all(connection, f"{FLOW_SELECT} ORDER BY f.updated_at DESC, f.id", (workspace_id,))
    else:
        rows = await _all(
            connection,
            f"{FLOW_SELECT} AND f.name ILIKE %s ORDER BY f.updated_at DESC, f.id",
            (workspace_id, f"%{needle}%"),
        )
    return [_flow_view(row) for row in rows]


async def _flow_row(connection: AsyncConnection, workspace_id: uuid.UUID, flow_id: uuid.UUID) -> tuple | None:
    return await _one(connection, f"{FLOW_SELECT} AND f.id = %s", (workspace_id, flow_id))


async def get_flow(
    connection: AsyncConnection, user_id: uuid.UUID, workspace_id: uuid.UUID, flow_id: uuid.UUID
) -> FlowView:
    if await _role(connection, workspace_id, user_id) is None:
        raise accounts.WorkspaceMissing()
    row = await _flow_row(connection, workspace_id, flow_id)
    if row is None:
        raise FlowMissing()
    return _flow_view(row)


async def _insert_flow_with_draft(
    connection: AsyncConnection,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    name: str,
    tags: tuple[str, ...],
    source_kind: str,
    sample_key: str | None,
    graph: dict[str, Any],
    layout: dict[str, Any],
    op_type: str,
) -> FlowView:
    flow = await _one(
        connection,
        """
        INSERT INTO app.flows (workspace_id, name, tags, source_kind, source_sample_key, created_by)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (workspace_id, name, list(tags), source_kind, sample_key, user_id),
    )
    if flow is None:  # pragma: no cover - the insert returns a row or raises
        raise RuntimeError("flow was not stored")
    flow_id = flow[0]
    draft = await _one(
        connection,
        """
        INSERT INTO app.drafts (workspace_id, flow_id, graph, layout, updated_by)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id, revision
        """,
        (workspace_id, flow_id, Jsonb(graph), Jsonb(layout), user_id),
    )
    if draft is None:  # pragma: no cover
        raise RuntimeError("draft was not stored")
    await connection.execute(
        """
        INSERT INTO app.draft_ops (workspace_id, draft_id, revision, op_type, payload, actor_user_id)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (workspace_id, draft[0], draft[1], op_type, Jsonb({"name": name}), user_id),
    )
    row = await _flow_row(connection, workspace_id, flow_id)
    if row is None:  # pragma: no cover
        raise RuntimeError("flow disappeared after insert")
    return _flow_view(row)


async def create_flow(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    *,
    name: str,
    tags: tuple[str, ...],
) -> FlowView:
    """Builder create: one flow, one pending draft and one create op in one commit."""
    _require_builder(await _role(connection, workspace_id, user_id))
    return await _insert_flow_with_draft(
        connection,
        workspace_id,
        user_id,
        name=name,
        tags=tags,
        source_kind="manual",
        sample_key=None,
        graph={"nodes": [], "edges": []},
        layout={"positions": {}},
        op_type="create",
    )


async def rename_flow(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    flow_id: uuid.UUID,
    *,
    name: str | None,
    tags: tuple[str, ...] | None,
    expected_version: int,
) -> FlowView:
    """Conditional rename under If-Match; the sample is a normal flow here."""
    _require_builder(await _role(connection, workspace_id, user_id))
    row = await _flow_row(connection, workspace_id, flow_id)
    if row is None:
        raise FlowMissing()
    if int(row[6]) != expected_version:
        raise FlowConflict(int(row[6]))
    next_name = row[1] if name is None or name.strip() == "" else name
    updated = await _one(
        connection,
        """
        UPDATE app.flows
        SET name = %s,
            tags = coalesce(%s, tags),
            version = version + 1,
            updated_at = now()
        WHERE workspace_id = %s AND id = %s AND version = %s
        RETURNING id
        """,
        (next_name, None if tags is None else list(tags), workspace_id, flow_id, expected_version),
    )
    if updated is None:
        fresh = await _flow_row(connection, workspace_id, flow_id)
        if fresh is None:
            raise FlowMissing()
        raise FlowConflict(int(fresh[6]))
    # A rename is a flow-level change, not a draft operation, so no draft_ops row
    # is written and the draft revision stays exactly where it was.
    result = await _flow_row(connection, workspace_id, flow_id)
    if result is None:  # pragma: no cover
        raise FlowMissing()
    return _flow_view(result)


async def get_draft(
    connection: AsyncConnection, user_id: uuid.UUID, workspace_id: uuid.UUID, flow_id: uuid.UUID
) -> DraftView:
    if await _role(connection, workspace_id, user_id) is None:
        raise accounts.WorkspaceMissing()
    row = await _one(
        connection,
        """
        SELECT flow_id, revision, graph, layout, validation, status, executable, updated_at
        FROM app.drafts
        WHERE workspace_id = %s AND flow_id = %s
        """,
        (workspace_id, flow_id),
    )
    if row is None:
        raise DraftMissing()
    return _draft_view(row)


async def save_draft(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    flow_id: uuid.UUID,
    *,
    graph: dict[str, Any],
    layout: dict[str, Any],
    expected_revision: int,
) -> DraftView:
    """Compare-and-set save. A stale revision changes nothing and says so."""
    _require_builder(await _role(connection, workspace_id, user_id))
    updated = await _one(
        connection,
        """
        UPDATE app.drafts
        SET graph = %s,
            layout = %s,
            revision = revision + 1,
            status = 'pending',
            validation = '[]'::jsonb,
            updated_by = %s,
            updated_at = now()
        WHERE workspace_id = %s AND flow_id = %s AND revision = %s
        RETURNING id, revision
        """,
        (Jsonb(graph), Jsonb(layout), user_id, workspace_id, flow_id, expected_revision),
    )
    if updated is None:
        current = await _one(
            connection,
            "SELECT revision FROM app.drafts WHERE workspace_id = %s AND flow_id = %s",
            (workspace_id, flow_id),
        )
        if current is None:
            raise DraftMissing()
        raise DraftConflict(int(current[0]))
    await connection.execute(
        """
        INSERT INTO app.draft_ops (workspace_id, draft_id, revision, op_type, payload, actor_user_id)
        VALUES (%s, %s, %s, 'save', %s, %s)
        """,
        (
            workspace_id,
            updated[0],
            updated[1],
            Jsonb({"nodes": len(graph.get("nodes", []))}),
            user_id,
        ),
    )
    await connection.execute(
        "UPDATE app.flows SET updated_at = now() WHERE workspace_id = %s AND id = %s",
        (workspace_id, flow_id),
    )
    row = await _one(
        connection,
        """
        SELECT flow_id, revision, graph, layout, validation, status, executable, updated_at
        FROM app.drafts
        WHERE workspace_id = %s AND flow_id = %s
        """,
        (workspace_id, flow_id),
    )
    if row is None:  # pragma: no cover - the update above guarantees the row
        raise DraftMissing()
    return _draft_view(row)


async def reset_sample(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    *,
    sample_key: str,
) -> FlowView:
    """Restore the synthetic sample in this workspace only.

    Creates it once if needed, then restores fixtures and bumps the draft
    revision. The user's own flows are never touched: the reset targets the one
    row with this sample key.
    """
    _require_builder(await _role(connection, workspace_id, user_id))
    if sample_key != SAMPLE_KEY:




        raise FlowMissing()
    existing = await _one(
        connection,
        "SELECT id FROM app.flows WHERE workspace_id = %s AND source_sample_key = %s",
        (workspace_id, sample_key),
    )
    if existing is None:
        return await _insert_flow_with_draft(
            connection,
            workspace_id,
            user_id,
            name=SAMPLE_NAME,
            tags=("sample", "synthetic"),
            source_kind="sample",
            sample_key=sample_key,
            graph=SAMPLE_GRAPH,
            layout=SAMPLE_LAYOUT,
            op_type="reset",
        )
    flow_id = existing[0]
    await connection.execute(
        """
        UPDATE app.flows
        SET name = %s, lifecycle = 'draft', version = version + 1, updated_at = now()
        WHERE workspace_id = %s AND id = %s
        """,
        (SAMPLE_NAME, workspace_id, flow_id),
    )
    draft = await _one(
        connection,
        """
        UPDATE app.drafts
        SET graph = %s, layout = %s, validation = '[]'::jsonb, status = 'pending',
            revision = revision + 1, updated_by = %s, updated_at = now()
        WHERE workspace_id = %s AND flow_id = %s
        RETURNING id, revision
        """,
        (Jsonb(SAMPLE_GRAPH), Jsonb(SAMPLE_LAYOUT), user_id, workspace_id, flow_id),
    )
    if draft is None:  # pragma: no cover - every flow has one draft
        raise DraftMissing()
    await connection.execute(
        """
        INSERT INTO app.draft_ops (workspace_id, draft_id, revision, op_type, payload, actor_user_id)
        VALUES (%s, %s, %s, 'reset', %s, %s)
        """,
        (workspace_id, draft[0], draft[1], Jsonb({"sample": sample_key}), user_id),
    )
    row = await _flow_row(connection, workspace_id, flow_id)
    if row is None:  # pragma: no cover
        raise FlowMissing()
    return _flow_view(row)


    if await _role(connection, workspace_id, user_id) is None:
        raise accounts.WorkspaceMissing()
    row = await _flow_row(connection, workspace_id, flow_id)
    if row is None:
        raise FlowMissing()
    return _flow_view(row)


async def validate_draft(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    flow_id: uuid.UUID,
    *,
    draft_revision: int,
    approve: bool = False,
) -> tuple[ir.CompileResult, ProjectionView | None]:
    """Compile one draft revision and, when asked and clean, store an immutable projection."""
    role = await _role(connection, workspace_id, user_id)
    if role is None:
        raise accounts.WorkspaceMissing()
    if role not in BUILDER_ROLES:
        raise accounts.RoleForbidden()
    row = await _one(
        connection,
        "SELECT revision, graph FROM app.drafts WHERE workspace_id = %s AND flow_id = %s",
        (workspace_id, flow_id),
    )
    if row is None:
        raise DraftMissing()
    if int(row[0]) != draft_revision:
        raise DraftConflict(int(row[0]))
    result = await ir.compile_graph(connection, row[1])
    if not approve or not result.executable:
        return result, None
    inserted = await _one(
        connection,
        """
        INSERT INTO app.flow_projections
          (workspace_id, flow_id, draft_revision, ir_schema, workflow_identity,
           decision_identity, projection, approved_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (flow_id, draft_revision) DO NOTHING
        RETURNING id, workflow_identity, decision_identity, created_at
        """,
        (
            workspace_id,
            flow_id,
            draft_revision,
            ir.IR_SCHEMA,
            result.workflow_identity,
            result.decision_identity,
            Jsonb(result.projection),
            user_id,
        ),
    )
    if inserted is not None:
        return result, ProjectionView(inserted[0], inserted[1], inserted[2], inserted[3])
    existing = await _one(
        connection,
        "SELECT id, workflow_identity, decision_identity, created_at FROM app.flow_projections "
        "WHERE workspace_id = %s AND flow_id = %s AND draft_revision = %s",
        (workspace_id, flow_id, draft_revision),
    )
    if existing is None:  # pragma: no cover - the conflict implies a row
        raise ProjectionConflict()
    if (existing[1], existing[2]) != (result.workflow_identity, result.decision_identity):
        raise ProjectionConflict()
    return result, ProjectionView(existing[0], existing[1], existing[2], existing[3])

