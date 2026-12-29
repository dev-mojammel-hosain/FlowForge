"""Back up the dev session rows, then apply the tenant migrations (with the
repaired migration 18) to the development database. Prints measured counts only.
"""
import pathlib
import sys

import psycopg

DSN = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
ROOT = pathlib.Path(__file__).resolve().parent.parent / "supabase" / "migrations"

with psycopg.connect(DSN, autocommit=True) as conn:
    exists = conn.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'app' "
        "AND table_name = '_backup_session_controls_20261223'"
    ).fetchone()[0]
    if exists == 0:
        conn.execute(
            "CREATE TABLE app._backup_session_controls_20261223 AS SELECT * FROM app.session_controls"
        )
    before_rows = conn.execute("SELECT count(*) FROM app.session_controls").fetchone()[0]
    backup_rows = conn.execute("SELECT count(*) FROM app._backup_session_controls_20261223").fetchone()[0]
    print(f"session rows before: {before_rows}; backup rows: {backup_rows}")

applied = 0
with psycopg.connect(DSN, autocommit=True) as conn:
    for path in sorted(ROOT.glob("*.sql")):
        conn.execute(path.read_text(encoding="utf-8"))
        applied += 1
print(f"applied {applied} migration files to the development database")

with psycopg.connect(DSN, autocommit=True) as conn:
    after_rows = conn.execute("SELECT count(*) FROM app.session_controls").fetchone()[0]
    nulls = conn.execute(
        "SELECT count(*) FROM app.session_controls WHERE last_activity_at IS NULL"
    ).fetchone()[0]
    versions = conn.execute(
        "SELECT count(*) FROM app.session_controls s JOIN app._backup_session_controls_20261223 b "
        "ON b.session_id = s.session_id AND b.user_id = s.user_id "
        "WHERE s.version = b.version + 1"
    ).fetchone()[0]
    print(f"session rows after: {after_rows}; null last_activity_at: {nulls}; version advanced by 1: {versions}")

# Repeat application must stay clean.
with psycopg.connect(DSN, autocommit=True) as conn:
    for path in sorted(ROOT.glob("*.sql")):
        conn.execute(path.read_text(encoding="utf-8"))
print("repeat application: ok")
sys.exit(0)
