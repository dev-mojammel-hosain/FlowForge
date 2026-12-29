"""Role behavior: positive reads, default denial, pooled identity and worker limits."""
from __future__ import annotations

import uuid

import psycopg
import pytest
from psycopg import errors


def connect_as(dsn: str, role: str) -> psycopg.Connection:
    connection = psycopg.connect(dsn)
    connection.execute(f"SET LOCAL ROLE {role}")
    return connection


def assume(connection: psycopg.Connection, role: str) -> None:
    """Start a new request transaction under the service role."""
    connection.execute(f"SET LOCAL ROLE {role}")


def identify(connection: psycopg.Connection, workspace_id: uuid.UUID, user_id: uuid.UUID) -> None:
    connection.execute("SELECT app.set_request_identity(%s, %s)", (workspace_id, user_id))


def test_positive_authorized_read_is_scoped_to_the_tenant(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    connection = connect_as(tenant_db, "flowforge_api")
    try:
        identify(connection, tenant["tenant_a"], tenant["user_a"])
        workspaces = connection.execute("SELECT id FROM app.workspaces").fetchall()
        assert [row[0] for row in workspaces] == [tenant["tenant_a"]]
        events = connection.execute("SELECT count(*) FROM app.events").fetchone()[0]
        assert events == 1, "only the caller's workspace events may be visible"
        memberships = connection.execute("SELECT count(*) FROM app.memberships").fetchone()[0]
        assert memberships == 1
        profiles = connection.execute("SELECT count(*) FROM app.profiles").fetchone()[0]
        assert profiles == 1, "a profile policy only exposes the caller's own row"
        connection.rollback()
    finally:
        connection.close()


def test_unscoped_api_read_is_denied(tenant_db: str) -> None:
    connection = connect_as(tenant_db, "flowforge_api")
    try:
        assert connection.execute("SELECT count(*) FROM app.events").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM app.workspaces").fetchone()[0] == 0
        connection.rollback()
    finally:
        connection.close()


def test_cross_tenant_insert_is_blocked(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    connection = connect_as(tenant_db, "flowforge_api")
    try:
        identify(connection, tenant["tenant_a"], tenant["user_a"])
        with pytest.raises(errors.InsufficientPrivilege) as excinfo:
            connection.execute(
                """
                INSERT INTO app.events (workspace_id, aggregate_type, aggregate_id, aggregate_sequence, workspace_position)
                VALUES (%s, 'note', %s, 1, 1)
                """,
                (tenant["tenant_b"], uuid.uuid4()),
            )
        assert "row-level security" in str(excinfo.value)
        connection.rollback()
    finally:
        connection.close()


def test_stale_pooled_identity_is_cleared_after_rollback(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    connection = connect_as(tenant_db, "flowforge_api")
    try:
        identify(connection, tenant["tenant_a"], tenant["user_a"])
        assert connection.execute("SELECT count(*) FROM app.events").fetchone()[0] == 1
        connection.rollback()
        # The same pooled connection is reused; a new request reassumes the role.
        assume(connection, "flowforge_api")
        assert connection.execute("SELECT app.current_workspace_id() IS NULL").fetchone()[0] is True
        assert connection.execute("SELECT app.current_user_id() IS NULL").fetchone()[0] is True
        assert connection.execute("SELECT count(*) FROM app.events").fetchone()[0] == 0
        with pytest.raises(errors.InsufficientPrivilege) as excinfo:
            connection.execute(
                """
                INSERT INTO app.events (workspace_id, aggregate_type, aggregate_id, aggregate_sequence, workspace_position)
                VALUES (%s, 'note', %s, 1, 1)
                """,
                (tenant["tenant_a"], uuid.uuid4()),
            )
        assert "row-level security" in str(excinfo.value)
        connection.rollback()
    finally:
        connection.close()
def test_worker_cannot_write_outside_its_role(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    connection = connect_as(tenant_db, "flowforge_worker")
    try:
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("UPDATE app.workspaces SET name = 'hijacked' WHERE id = %s", (tenant["tenant_a"],))
        connection.rollback()
        assume(connection, "flowforge_worker")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("UPDATE app.outbox SET payload = '{}'::jsonb WHERE workspace_id = %s", (tenant["tenant_a"],))
        connection.rollback()
        assume(connection, "flowforge_worker")
        identify(connection, tenant["tenant_a"], tenant["user_a"])
        updated = connection.execute(
            "UPDATE app.outbox SET attempts = attempts + 1 WHERE workspace_id = %s", (tenant["tenant_a"],)
        ).rowcount
        assert updated == 1, "the worker may only move outbox retry columns inside its workspace"
        connection.rollback()
    finally:
        connection.close()


def test_worker_cannot_read_another_workspace(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    connection = connect_as(tenant_db, "flowforge_worker")
    try:
        identify(connection, tenant["tenant_b"], tenant["user_b"])
        events = connection.execute("SELECT workspace_id FROM app.events").fetchall()
        assert [row[0] for row in events] == [tenant["tenant_b"]]
        connection.rollback()
    finally:
        connection.close()


def test_events_are_append_only_for_the_api(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    connection = connect_as(tenant_db, "flowforge_api")
    try:
        identify(connection, tenant["tenant_a"], tenant["user_a"])
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("UPDATE app.events SET data = '{}'::jsonb")
        connection.rollback()
        assume(connection, "flowforge_api")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("DELETE FROM app.events")
        connection.rollback()
    finally:
        connection.close()


def test_browser_roles_cannot_write_tenant_rows(tenant_db: str, tenant: dict[str, uuid.UUID]) -> None:
    for role in ("anon", "authenticated"):
        connection = connect_as(tenant_db, role)
        try:
            with pytest.raises(errors.InsufficientPrivilege):
                connection.execute(
                    "INSERT INTO app.workspaces (name, owner_user_id) VALUES ('x', %s)", (tenant["user_a"],)
                )
            connection.rollback()
        finally:
            connection.close()

