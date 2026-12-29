"""Prove the migration 18 upgrade repair on disposable databases.

1. Fresh installation: all migrations apply twice with identical catalogs.
2. Upgrade from the previous populated schema: migrations 1..17, then seeded
   session_controls rows (active, revoked and stepped-up), then 18..20.
3. Version increments by exactly one per backfilled row; every row survives.
4. Repeated execution of 18..20 on the upgraded database changes nothing.
5. Session terminal and version triggers still refuse invalid updates.
No development data is touched; both databases are dropped at the end.
"""
from __future__ import annotations

import pathlib
import sys
import uuid

import psycopg

BASE = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent / "supabase" / "migrations"


def files() -> list[pathlib.Path]:
    return sorted(ROOT.glob("*.sql"))


def create(name: str) -> str:
    with psycopg.connect(BASE, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    return f"{BASE.rpartition('/')[0]}/{name}"


def drop(name: str) -> None:
    with psycopg.connect(BASE, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
            (name,),
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{name}"')


def apply(conn: psycopg.Connection, paths: list[pathlib.Path]) -> None:
    for path in paths:
        conn.execute(path.read_text(encoding="utf-8"))


def catalog(conn: psycopg.Connection) -> list[tuple]:
    return conn.execute(
        """
        SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity,
               coalesce((SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid), 0)
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'app' AND c.relkind IN ('r', 'p')
        ORDER BY c.relname
        """
    ).fetchall()


def fresh_install(migrations: list[pathlib.Path]) -> None:
    name = f"ff_m18_fresh_{uuid.uuid4().hex[:8]}"
    dsn = create(name)
    try:
        with psycopg.connect(dsn, autocommit=True) as conn:
            apply(conn, migrations)
            first = catalog(conn)
            apply(conn, migrations)
            second = catalog(conn)
        assert first == second, "fresh install catalogs differ between runs"
        print(f"fresh: {len(migrations)} files applied twice, {len(first)} app tables identical")
    finally:
        drop(name)


def upgrade(before: list[pathlib.Path], after: list[pathlib.Path]) -> None:
    name = f"ff_m18_upgrade_{uuid.uuid4().hex[:8]}"
    dsn = create(name)
    try:
        with psycopg.connect(dsn, autocommit=True) as conn:
            apply(conn, before)
            user_id, workspace_id = uuid.uuid4(), uuid.uuid4()
            conn.execute("INSERT INTO auth.users (id, email) VALUES (%s, %s)", (user_id, "m18@example.test"))
            conn.execute(
                "INSERT INTO app.workspaces (id, name, owner_user_id) VALUES (%s, 'Upgrade', %s)",
                (workspace_id, user_id),
            )
            sessions = [(uuid.uuid4(), None, 1), (uuid.uuid4(), "2026-12-20T00:00:00+00:00", 4), (uuid.uuid4(), None, 7)]
            for session_id, revoked_at, version in sessions:
                conn.execute(
                    """
                    INSERT INTO app.session_controls
                      (session_id, user_id, workspace_id, first_seen_at, last_seen_at, revoked_at, version)
                    VALUES (%s, %s, %s, now() - interval '2 days', now() - interval '1 hour', %s, %s)
                    """,
                    (session_id, user_id, workspace_id, revoked_at, version),
                )
            apply(conn, after)
            rows = conn.execute(
                "SELECT session_id, version, last_activity_at FROM app.session_controls ORDER BY session_id"
            ).fetchall()
            assert len(rows) == len(sessions), "rows were lost during the upgrade"
            versions = {row[0]: int(row[1]) for row in rows}
            for session_id, _revoked, version in sessions:
                assert versions[session_id] == version + 1, (session_id, versions[session_id], version)
            assert all(row[2] is not None for row in rows), "last_activity_at was not backfilled"
            upgraded = catalog(conn)

            apply(conn, after)
            again = conn.execute("SELECT session_id, version FROM app.session_controls ORDER BY session_id").fetchall()
            assert {r[0]: int(r[1]) for r in again} == versions, "repeat execution changed a version"
            assert catalog(conn) == upgraded, "repeat execution changed the catalog"

            revoked = [s for s in sessions if s[1] is not None]
            refused_terminal = False
            try:
                conn.execute(
                    "UPDATE app.session_controls SET revoked_at = NULL, version = version + 1 WHERE session_id = %s",
                    (revoked[0][0],),
                )
            except psycopg.Error:
                refused_terminal = True
            assert refused_terminal, "the terminal trigger stopped refusing a revoked session"
            refused_version = False
            try:
                conn.execute(
                    "UPDATE app.session_controls SET last_activity_at = now() WHERE session_id = %s",
                    (revoked[0][0],),
                )
            except psycopg.Error:
                refused_version = True
            assert refused_version, "the version trigger stopped refusing an unversioned update"
            nulls = conn.execute("SELECT count(*) FROM app.session_controls WHERE last_activity_at IS NULL").fetchone()[0]
            assert nulls == 0
        print(
            f"upgrade: {len(before)} prior files then {len(after)} upgrade files; {len(rows)} session rows preserved; "
            "versions incremented by 1; repeat execution unchanged; terminal and version triggers still refuse"
        )
    finally:
        drop(name)


def main() -> int:
    migrations = files()
    before = [p for p in migrations if p.name < "20261223120018"]
    after = [p for p in migrations if p.name >= "20261223120018"]
    assert any(p.name.startswith("20261223120018") for p in after), "migration 18 is missing"
    fresh_install(migrations)
    upgrade(before, after)
    return 0


if __name__ == "__main__":
    sys.exit(main())
