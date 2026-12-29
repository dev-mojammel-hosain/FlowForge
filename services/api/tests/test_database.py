"""Database readiness, isolated schemas and the unavailable-database envelope."""
from __future__ import annotations

import httpx
import psycopg
import pytest

from app.config import Settings
from app.main import create_app

from .conftest import TEST_DATABASE_URL


async def test_ready_reports_the_real_database(client: httpx.AsyncClient) -> None:
    response = await client.get("/internal/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["database"] == "ok"
    assert response.headers["x-request-id"] == body["request_id"]


def test_isolated_schema_lives_and_dies_with_the_test(isolated_schema: str) -> None:
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as connection:
        row = connection.execute(
            "SELECT table_schema FROM information_schema.tables WHERE table_schema = %s AND table_name = 'probe'",
            (isolated_schema,),
        ).fetchone()
        assert row is not None and row[0] == isolated_schema
    assert isolated_schema.startswith("ff_test_")


async def _client_for(settings: Settings) -> tuple[httpx.AsyncClient, object]:
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    http = httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1")
    return http, app


async def test_unavailable_database_is_a_normalized_503_not_a_crash() -> None:
    settings = Settings(
        env="test",
        database_url="postgresql://postgres:postgres@127.0.0.1:59999/postgres",
        db_pool_timeout_seconds=0.5,
    )
    http, app = await _client_for(settings)
    assert hasattr(app, "router")
    async with app.router.lifespan_context(app):  # type: ignore[attr-defined]
        async with http:
            live = await http.get("/internal/health/live")
            assert live.status_code == 200, "liveness must not depend on the database"
            ready = await http.get("/internal/health/ready")
            assert ready.status_code == 503
            body = ready.json()
            assert body["error"]["code"] == "database_unavailable"
            assert ready.headers["x-request-id"] == body["request_id"]


async def test_pool_closes_with_the_lifespan(settings: Settings) -> None:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        pool = app.state.db._pool  # noqa: SLF001 - the test asserts lifecycle state
        assert pool.closed is False
    assert pool.closed is True
