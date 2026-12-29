"""Tenant constraints: uniqueness, versions, immutable ids and composite keys."""
from __future__ import annotations

import uuid

import psycopg
import pytest
from psycopg import errors


def test_owner_uniqueness(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    with psycopg.connect(tenant_db) as connection:
        with pytest.raises(errors.UniqueViolation):
            connection.execute(
                "INSERT INTO app.memberships (workspace_id, user_id, role) VALUES (%s, %s, 'owner')",
                (tenant["tenant_a"], tenant["user_b"]),
            )
        connection.rollback()


def test_version_conflict_is_refused(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    with psycopg.connect(tenant_db) as connection:
        with pytest.raises(errors.Error) as excinfo:
            connection.execute(
                "UPDATE app.workspaces SET name = %s, version = version + 2 WHERE id = %s",
                ("Renamed", tenant["tenant_a"]),
            )
        assert "version_conflict" in str(excinfo.value)
        connection.rollback()


def test_immutable_id_is_refused(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    with psycopg.connect(tenant_db) as connection:
        with pytest.raises(errors.Error) as excinfo:
            connection.execute(
                "UPDATE app.workspaces SET id = %s, version = version + 1 WHERE id = %s",
                (uuid.uuid4(), tenant["tenant_a"]),
            )
        assert "immutable_id" in str(excinfo.value)
        connection.rollback()


def test_composite_key_blocks_a_foreign_tenant_event(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    with psycopg.connect(tenant_db) as connection:
        with pytest.raises(errors.ForeignKeyViolation):
            connection.execute(
                "INSERT INTO app.outbox (workspace_id, event_id, destination) VALUES (%s, %s, 'local')",
                (tenant["tenant_b"], tenant["event_a"]),
            )
        connection.rollback()


def test_positions_never_skip_after_a_rollback(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    connection = psycopg.connect(tenant_db)
    try:
        insert = (
            "INSERT INTO app.events (workspace_id, aggregate_type, aggregate_id, aggregate_sequence, workspace_position)"
            " VALUES (%s, 'note', %s, 1, 1) RETURNING workspace_position"
        )
        first = connection.execute(insert, (tenant["tenant_a"], uuid.uuid4())).fetchone()[0]
        connection.rollback()
        second = connection.execute(insert, (tenant["tenant_a"], uuid.uuid4())).fetchone()[0]
        connection.rollback()
        assert first == second, "a rollback must roll the workspace counter back too"
        assert first >= 1
    finally:
        connection.close()


def test_event_positions_are_serialized_per_workspace(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    with psycopg.connect(tenant_db) as connection:
        connection.execute(
            "INSERT INTO app.events (workspace_id, aggregate_type, aggregate_id, aggregate_sequence, workspace_position)"
            " VALUES (%s, 'note', %s, 1, 1), (%s, 'note', %s, 1, 1)",
            (tenant["tenant_a"], uuid.uuid4(), tenant["tenant_a"], uuid.uuid4()),
        )
        rows = connection.execute(
            "SELECT workspace_position FROM app.events WHERE workspace_id = %s ORDER BY workspace_position",
            (tenant["tenant_a"],),
        ).fetchall()
        positions = [row[0] for row in rows]
        assert len(positions) == len(set(positions)), "positions must be unique per workspace"
        counter = connection.execute(
            "SELECT last_position FROM app.event_counters WHERE workspace_id = %s",
            (tenant["tenant_a"],),
        ).fetchone()[0]
        assert counter == positions[-1]
        connection.rollback()
