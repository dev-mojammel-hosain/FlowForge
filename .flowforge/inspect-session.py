import psycopg

conn = psycopg.connect("postgresql://postgres:postgres@127.0.0.1:54322/postgres")
print("rows", conn.execute("select count(*) from app.session_controls").fetchone())
print("orphans", conn.execute(
    "select count(*) from app.session_controls s left join auth.users u on u.id = s.user_id where u.id is null"
).fetchone())
print("columns", [
    row[0] for row in conn.execute(
        "select column_name from information_schema.columns where table_schema = 'app' and table_name = 'session_controls' order by ordinal_position"
    ).fetchall()
])
print("sample", conn.execute(
    "select user_id, revoked_at is not null as revoked, version from app.session_controls limit 5"
).fetchall())
print("users", conn.execute("select count(*) from auth.users").fetchone())
