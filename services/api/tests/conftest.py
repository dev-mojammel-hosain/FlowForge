"""Shared fixtures.

Tests talk to the real local Supabase Postgres through an isolated schema, and
the in-process API runs its real lifespan so the pool is opened and closed the
same way uvicorn would. Nothing here resets a database: every fixture creates a
unique schema and drops only that schema.
"""
from __future__ import annotations

import base64
import json
import os
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timedelta, timezone as dt_timezone

import httpx
import jwt as pyjwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.platform_compat import ensure_windows_selector_loop

ensure_windows_selector_loop()

from app.config import Settings  # noqa: E402 - the loop policy must be set first
from app.main import create_app  # noqa: E402

TEST_DATABASE_URL = os.environ.get(
    "FF_API_TEST_DATABASE_URL",
    "postgresql://postgres:postgres@127.0.0.1:54322/postgres",
)


@pytest.fixture()
def settings() -> Settings:
    return Settings(env="test", database_url=TEST_DATABASE_URL, db_pool_timeout_seconds=2.0)


@pytest.fixture()
async def client(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
            yield http


@pytest.fixture()
def isolated_schema() -> Iterator[str]:
    schema = f"ff_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as connection:
        connection.execute(f'CREATE SCHEMA "{schema}"')
        connection.execute(f'CREATE TABLE "{schema}".probe (id integer PRIMARY KEY, note text NOT NULL)')
        connection.execute(f'INSERT INTO "{schema}".probe (id, note) VALUES (%s, %s)', (1, "isolated"))
        row = connection.execute(f'SELECT note FROM "{schema}".probe WHERE id = 1').fetchone()
        assert row is not None and row[0] == "isolated"
    yield schema
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as connection:
        connection.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        remaining = connection.execute(
            "SELECT schema_name FROM information_schema.schemata WHERE schema_name = %s",
            (schema,),
        ).fetchone()
        assert remaining is None, "the isolated schema must be gone after the test"


# --- Tenant foundation fixtures (B04) -------------------------------------


def _create_database(name: str) -> str:
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as connection:
        connection.execute(f'CREATE DATABASE "{name}"')
    return f"{TEST_DATABASE_URL.rpartition('/')[0]}/{name}"


def _drop_database(name: str) -> None:
    """Drop a throwaway test database, tolerating a transient cluster backend.

    A freshly created database can briefly hold an internal backend (an
    autovacuum worker, for example) that the test role may not terminate. That
    is a teardown race in the cluster, not a failed assertion, so the teardown
    retries a few times before giving up.
    """
    last_error: Exception | None = None
    for _ in range(6):
        try:
            with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as connection:
                connection.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = %s AND pid <> pg_backend_pid() AND backend_type = 'client backend'",
                    (name,),
                )
                connection.execute(f'DROP DATABASE IF EXISTS "{name}"')
            return
        except (psycopg.errors.InsufficientPrivilege, psycopg.errors.ObjectInUse) as error:
            last_error = error
            time.sleep(0.5)
    assert last_error is not None
    raise last_error


@pytest.fixture(scope="module")
def tenant_db() -> Iterator[str]:
    from tools.db_admin import apply_migrations

    name = f"ff_test_tenant_{uuid.uuid4().hex[:10]}"
    dsn = _create_database(name)
    try:
        apply_migrations(dsn)
        yield dsn
    finally:
        _drop_database(name)


def tenant_ids() -> dict[str, uuid.UUID]:
    keys = ("tenant_a", "tenant_b", "user_a", "user_b", "agg_a", "agg_b")
    return {key: uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge-b04/{key}") for key in keys}


@pytest.fixture(scope="module")
def tenant(tenant_db: str) -> dict[str, uuid.UUID]:
    ids = tenant_ids()
    with psycopg.connect(tenant_db, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO auth.users (id, email) VALUES (%s, %s), (%s, %s)",
            (ids["user_a"], "a@example.test", ids["user_b"], "b@example.test"),
        )
        connection.execute(
            "INSERT INTO app.profiles (id, display_name) VALUES (%s, %s), (%s, %s)",
            (ids["user_a"], "Owner A", ids["user_b"], "Owner B"),
        )
        connection.execute(
            "INSERT INTO app.workspaces (id, name, owner_user_id) VALUES (%s, %s, %s), (%s, %s, %s)",
            (ids["tenant_a"], "Workspace A", ids["user_a"], ids["tenant_b"], "Workspace B", ids["user_b"]),
        )
        connection.execute(
            """
            INSERT INTO app.memberships (workspace_id, user_id, role)
            VALUES (%s, %s, 'owner'), (%s, %s, 'owner')
            """,
            (ids["tenant_a"], ids["user_a"], ids["tenant_b"], ids["user_b"]),
        )
        event_a = connection.execute(
            """
            INSERT INTO app.events (workspace_id, aggregate_type, aggregate_id, aggregate_sequence, workspace_position)
            VALUES (%s, 'note', %s, 1, 1) RETURNING id
            """,
            (ids["tenant_a"], ids["agg_a"]),
        ).fetchone()[0]
        event_b = connection.execute(
            """
            INSERT INTO app.events (workspace_id, aggregate_type, aggregate_id, aggregate_sequence, workspace_position)
            VALUES (%s, 'note', %s, 1, 1) RETURNING id
            """,
            (ids["tenant_b"], ids["agg_b"]),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO app.outbox (workspace_id, event_id, destination) VALUES (%s, %s, 'local'), (%s, %s, 'local')",
            (ids["tenant_a"], event_a, ids["tenant_b"], event_b),
        )
    ids["event_a"] = event_a
    ids["event_b"] = event_b
    return ids


# --- Verified session fixtures (B05) --------------------------------------

B05_ISSUER = "http://127.0.0.1:54321/auth/v1"
B05_KID = "b05-test-signing-key"


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def jwks_for(key: ec.EllipticCurvePrivateKey, kid: str = B05_KID) -> dict[str, object]:
    numbers = key.public_key().public_numbers()
    return {
        "keys": [
            {
                "kty": "EC",
                "crv": "P-256",
                "kid": kid,
                "alg": "ES256",
                "use": "sig",
                "x": _b64url(numbers.x.to_bytes(32, "big")),
                "y": _b64url(numbers.y.to_bytes(32, "big")),
            }
        ]
    }


def mint_access_token(
    key: ec.EllipticCurvePrivateKey,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID | None = None,
    issuer: str = B05_ISSUER,
    audience: str = "authenticated",
    expires_in: int = 3600,
    role: str = "authenticated",
    kid: str = B05_KID,
    include_session: bool = True,
) -> str:
    """Mint an ES256 token shaped like the local Supabase access token."""
    now = datetime.now(dt_timezone.utc)
    claims: dict[str, object] = {
        "iss": issuer,
        "aud": audience,
        "sub": str(user_id),
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_in)).timestamp()),
        "email": "synthetic@example.test",
        "is_anonymous": False,
        "aal": "aal1",
        "amr": [{"method": "password", "timestamp": int(now.timestamp())}],
        "app_metadata": {"provider": "email"},
        "user_metadata": {},
    }
    if include_session:
        claims["session_id"] = str(session_id or uuid.uuid4())
    return pyjwt.encode(claims, key, algorithm="ES256", headers={"kid": kid})


@pytest.fixture(scope="module")
def signing_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture()
def api_settings(tenant_db: str, signing_key: ec.EllipticCurvePrivateKey) -> Settings:
    return Settings(
        env="test",
        database_url=tenant_db,
        db_pool_timeout_seconds=2.0,
        supabase_url="http://127.0.0.1:54321",
        supabase_jwks_json=json.dumps(jwks_for(signing_key)),
    )


@pytest.fixture()
async def api(api_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(api_settings)
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
            yield http


def seed_users(dsn: str, *user_ids: uuid.UUID) -> None:
    with psycopg.connect(dsn, autocommit=True) as connection:
        for user_id in user_ids:
            connection.execute(
                "INSERT INTO auth.users (id, email) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING",
                (user_id, f"synthetic-{user_id.hex[:8]}@example.test"),
            )


def seed_workspace(
    dsn: str,
    *,
    workspace_id: uuid.UUID,
    owner_id: uuid.UUID,
    name: str,
    timezone: str = "UTC",
    kind: str = "personal",
    members: dict[uuid.UUID, str] | None = None,
) -> None:
    seed_users(dsn, owner_id, *(members or {}))
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO app.workspaces (id, name, timezone, kind, owner_user_id) VALUES (%s, %s, %s, %s, %s)",
            (workspace_id, name, timezone, kind, owner_id),
        )
        connection.execute(
            "INSERT INTO app.memberships (workspace_id, user_id, role) VALUES (%s, %s, 'owner')",
            (workspace_id, owner_id),
        )
        for user_id, role in (members or {}).items():
            connection.execute(
                "INSERT INTO app.memberships (workspace_id, user_id, role) VALUES (%s, %s, %s)",
                (workspace_id, user_id, role),
            )


def count_rows(dsn: str, table: str, where: str = "TRUE", params: tuple[object, ...] = ()) -> int:
    assert table in {
        "workspaces",
        "memberships",
        "events",
        "outbox",
        "session_controls",
        "flows",
        "drafts",
        "draft_ops",
    }
    with psycopg.connect(dsn, autocommit=True) as connection:
        return int(connection.execute(f"SELECT count(*) FROM app.{table} WHERE {where}", params).fetchone()[0])

