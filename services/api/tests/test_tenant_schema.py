"""Catalog-driven tenant isolation for B04 (F-066).

The catalog test discovers every table in schema app, so a later batch that adds
a business table without RLS, a policy or correct grants fails here instead of
shipping an exposed table.
"""
from __future__ import annotations

import psycopg
import pytest
from psycopg import errors

REQUIRED_TABLES = {
    "workspaces",
    "profiles",
    "memberships",
    "session_controls",
    "event_counters",
    "events",
    "outbox",
    "inbox_receipts",
    "idempotency_keys",
    "trigger_deliveries",
}


def business_tables(connection: psycopg.Connection) -> list[str]:
    rows = connection.execute(
        """
        SELECT c.relname
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'app' AND c.relkind = 'r'
        ORDER BY c.relname
        """
    ).fetchall()
    return [row[0] for row in rows]


def test_every_discovered_business_table_is_forced_private(tenant_db: str) -> None:
    with psycopg.connect(tenant_db, autocommit=True) as connection:
        tables = business_tables(connection)
        assert REQUIRED_TABLES.issubset(set(tables)), "the batch must create its full table set"
        for table in tables:
            rls, forced = connection.execute(
                """
                SELECT c.relrowsecurity, c.relforcerowsecurity
                FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'app' AND c.relname = %s
                """,
                (table,),
            ).fetchone()
            assert rls, f"{table} must enable row level security"
            assert forced, f"{table} must force row level security for its owner too"
            policies = connection.execute(
                "SELECT count(*) FROM pg_policies WHERE schemaname = 'app' AND tablename = %s",
                (table,),
            ).fetchone()[0]
            assert policies > 0, f"{table} must define at least one policy"


def test_f066_table_isolation(tenant_db: str, tenant: dict[str, object]) -> None:
    """A browser with the publishable key and a signed-in user reaches nothing."""
    with psycopg.connect(tenant_db, autocommit=True) as connection:
        tables = business_tables(connection)
        assert tables, "the catalog must discover the tenant tables"
        for table in tables:
            for role in ("anon", "authenticated"):
                for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                    assert not connection.execute(
                        "SELECT has_table_privilege(%s, %s, %s)",
                        (role, f"app.{table}", privilege),
                    ).fetchone()[0], f"{role} must not hold {privilege} on app.{table}"
            public_insert = connection.execute(
                """
                SELECT count(*)
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace,
                aclexplode(COALESCE(c.relacl, acldefault('r', c.relowner))) g
                WHERE n.nspname = 'app' AND c.relname = %s
                  AND g.grantee = 0 AND g.privilege_type = 'INSERT'
                """,
                (table,),
            ).fetchone()[0]
            assert public_insert == 0, f"PUBLIC must not hold INSERT on app.{table}"

    with psycopg.connect(tenant_db) as connection:
        connection.execute("SET ROLE authenticated")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("SELECT count(*) FROM app.events")
        connection.rollback()
        connection.execute("SET ROLE anon")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("INSERT INTO app.memberships (workspace_id, user_id, role) VALUES (%s, %s, 'owner')", (tenant["tenant_a"], tenant["user_a"]))
        connection.rollback()


def test_functions_are_not_publicly_executable(tenant_db: str) -> None:
    with psycopg.connect(tenant_db, autocommit=True) as connection:
        rows = connection.execute(
            """
            SELECT p.proname,
                   COALESCE((SELECT bool_or(g.grantee = 0) FROM aclexplode(p.proacl) g), p.proacl IS NULL),
                   has_function_privilege('anon', p.oid, 'EXECUTE'),
                   has_function_privilege('authenticated', p.oid, 'EXECUTE'),
                   p.prosecdef,
                   COALESCE(array_to_string(p.proconfig, ','), '')
            FROM pg_proc p
            JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'app'
            """
        ).fetchall()
        assert rows, "the tenant schema must define its guard functions"
        for name, public_exec, anon_exec, auth_exec, security_definer, config in rows:
            assert not public_exec, f"PUBLIC must not execute app.{name}"
            assert not anon_exec, f"anon must not execute app.{name}"
            assert not auth_exec, f"authenticated must not execute app.{name}"
            if security_definer:
                assert "search_path" in config, f"definer function app.{name} must pin search_path"
