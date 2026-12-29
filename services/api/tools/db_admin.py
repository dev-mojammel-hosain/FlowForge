"""Database administration for the tenant foundation.

  python -m tools.db_admin verify   --maintenance-dsn DSN
  python -m tools.db_admin apply    --dsn DSN
  python -m tools.db_admin fingerprint --dsn DSN

`verify` applies every migration to two throwaway databases, fingerprints the
resulting catalog (tables, policies, grants, functions) and compares them. It
never touches an existing database: it creates and drops only its own.
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = ROOT / "supabase" / "migrations"
ADMIN_ROLES = ("flowforge_api", "flowforge_worker", "flowforge_relay", "anon", "authenticated")
PRIVILEGES = ("select", "insert", "update", "delete")


def migration_files() -> list[Path]:
    files = sorted(MIGRATIONS.glob("*.sql"))
    if not files:
        raise SystemExit(f"no migrations found in {MIGRATIONS}")
    return files


def apply_migrations(dsn: str) -> list[str]:
    applied: list[str] = []
    with psycopg.connect(dsn, autocommit=True) as connection:
        for file in migration_files():
            connection.execute(file.read_text(encoding="utf-8"))
            applied.append(file.name)
    return applied


def _tables(connection: psycopg.Connection) -> list[dict[str, object]]:
    rows = connection.execute(
        """
        select c.relname, c.relrowsecurity, c.relforcerowsecurity
        from pg_class c
        join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'app' and c.relkind = 'r'
        order by c.relname
        """
    ).fetchall()
    return [{"name": r[0], "rls": r[1], "forced": r[2]} for r in rows]


def _policies(connection: psycopg.Connection) -> list[dict[str, object]]:
    rows = connection.execute(
        """
        select tablename, policyname, cmd, roles::text
        from pg_policies
        where schemaname = 'app'
        order by tablename, policyname
        """
    ).fetchall()
    return [{"table": r[0], "name": r[1], "cmd": r[2], "roles": r[3]} for r in rows]


def _grants(connection: psycopg.Connection) -> dict[str, dict[str, object]]:
    tables = [t["name"] for t in _tables(connection)]
    matrix: dict[str, dict[str, object]] = {}
    for role in ADMIN_ROLES:
        row: dict[str, object] = {}
        for table in tables:
            row[table] = {
                privilege: connection.execute(
                    "select has_table_privilege(%s, %s, %s)", (role, f"app.{table}", privilege)
                ).fetchone()[0]
                for privilege in PRIVILEGES
            }
        matrix[role] = row
    return matrix


def _functions(connection: psycopg.Connection) -> list[dict[str, object]]:
    rows = connection.execute(
        """
        select p.proname,
               p.prosecdef,
               coalesce(array_to_string(p.proconfig, ','), ''),
               coalesce((select bool_or(g.grantee = 0) from aclexplode(p.proacl) g), p.proacl is null),
               has_function_privilege('anon', p.oid, 'EXECUTE'),
               has_function_privilege('authenticated', p.oid, 'EXECUTE')
        from pg_proc p
        join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'app'
        order by p.proname
        """
    ).fetchall()
    return [
        {
            "name": r[0],
            "security_definer": r[1],
            "config": r[2],
            "public_executable": r[3],
            "anon_executable": r[4],
            "authenticated_executable": r[5],
        }
        for r in rows
    ]


def fingerprint(dsn: str) -> dict[str, object]:
    with psycopg.connect(dsn, autocommit=True) as connection:
        return {
            "tables": _tables(connection),
            "policies": _policies(connection),
            "grants": _grants(connection),
            "functions": _functions(connection),
        }


def _create_database(maintenance_dsn: str, name: str) -> str:
    with psycopg.connect(maintenance_dsn, autocommit=True) as connection:
        connection.execute(f'create database "{name}"')
    base, _, _ = maintenance_dsn.rpartition("/")
    return f"{base}/{name}"


def _drop_database(maintenance_dsn: str, name: str) -> None:
    with psycopg.connect(maintenance_dsn, autocommit=True) as connection:
        connection.execute(
            "select pg_terminate_backend(pid) from pg_stat_activity where datname = %s and pid <> pg_backend_pid()",
            (name,),
        )
        connection.execute(f'drop database if exists "{name}"')


def verify(maintenance_dsn: str) -> dict[str, object]:
    created: list[str] = []
    fingerprints: list[dict[str, object]] = []
    try:
        for _ in range(2):
            name = f"ff_b04_{uuid.uuid4().hex[:10]}"
            _create_database(maintenance_dsn, name)
            created.append(name)
            dsn = f"{maintenance_dsn.rpartition('/')[0]}/{name}"
            applied = apply_migrations(dsn)
            fingerprints.append({"database": name, "applied": applied, "fingerprint": fingerprint(dsn)})
    finally:
        for name in created:
            _drop_database(maintenance_dsn, name)
    identical = fingerprints[0]["fingerprint"] == fingerprints[1]["fingerprint"]
    return {
        "databases": [entry["database"] for entry in fingerprints],
        "migrations": fingerprints[0]["applied"],
        "identical": identical,
        "fingerprint": fingerprints[0]["fingerprint"] if identical else None,
    }


def purge_account(dsn: str, user_id: str) -> dict[str, int]:
    """Delete one synthetic account's app rows so its auth row can be removed.

    Probe-only helper: it removes only rows keyed by the given user id, never a
    database and never another account.
    """
    removed: dict[str, int] = {}
    with psycopg.connect(dsn, autocommit=True) as connection:
        removed["workspaces"] = connection.execute(
            "delete from app.workspaces where owner_user_id = %s", (user_id,)
        ).rowcount
        removed["memberships"] = connection.execute(
            "delete from app.memberships where user_id = %s", (user_id,)
        ).rowcount
        removed["session_controls"] = connection.execute(
            "delete from app.session_controls where user_id = %s", (user_id,)
        ).rowcount
        removed["profiles"] = connection.execute(
            "delete from app.profiles where id = %s", (user_id,)
        ).rowcount
    return removed


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="db_admin")
    sub = parser.add_subparsers(dest="command", required=True)
    verify_parser = sub.add_parser("verify")
    verify_parser.add_argument("--maintenance-dsn", required=True)
    apply_parser = sub.add_parser("apply")
    apply_parser.add_argument("--dsn", required=True)
    print_parser = sub.add_parser("fingerprint")
    print_parser.add_argument("--dsn", required=True)
    purge_parser = sub.add_parser("purge-account")
    purge_parser.add_argument("--dsn", required=True)
    purge_parser.add_argument("--user", required=True)
    args = parser.parse_args(argv[1:])

    if args.command == "verify":
        result = verify(args.maintenance_dsn)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["identical"] else 1
    if args.command == "apply":
        print(json.dumps({"applied": apply_migrations(args.dsn)}, indent=2))
        return 0
    if args.command == "purge-account":
        print(json.dumps({"removed": purge_account(args.dsn, args.user)}, indent=2, sort_keys=True))
        return 0
    print(json.dumps(fingerprint(args.dsn), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
