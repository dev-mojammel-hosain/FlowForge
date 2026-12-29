"""Lifespan-managed Postgres pool.

The pool opens without blocking the process: an unreachable database must not
prevent the liveness probe from answering, it must turn the readiness probe
into a normalized 503. Nothing here resets or migrates a database.

`request()` is the only way the API touches business rows: one transaction,
`SET LOCAL ROLE flowforge_api` and the transaction-local identity, so row level
security sees exactly the signed-in user and workspace and a rollback clears it.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from .config import Settings

logger = logging.getLogger("flowforge.api")


class Database:
    def __init__(self, settings: Settings) -> None:
        self._timeout = settings.db_pool_timeout_seconds
        self._pool = AsyncConnectionPool(
            conninfo=settings.database_url,
            min_size=settings.db_pool_min_size,
            max_size=settings.db_pool_max_size,
            timeout=settings.db_pool_timeout_seconds,
            open=False,
            # A browser that aborts a read mid-transaction must not strand a
            # connection: a checkout probes the link and discards a dead one.
            check=AsyncConnectionPool.check_connection,
            max_idle=120,
            kwargs={"autocommit": True},
        )

    async def open(self) -> None:
        await self._pool.open(wait=False)

    async def close(self) -> None:
        await self._pool.close()

    @asynccontextmanager
    async def request(self, *, user_id: UUID, workspace_id: UUID | None = None) -> AsyncIterator[AsyncConnection]:
        """One request transaction under a non-bypass role and local identity."""
        async with self._pool.connection(timeout=self._timeout) as connection:
            async with connection.transaction():
                await connection.execute("SET LOCAL ROLE flowforge_api")
                await connection.execute(
                    "SELECT app.set_request_identity(%s::uuid, %s::uuid)",
                    (workspace_id, user_id),
                )
                yield connection

    async def ping(self) -> bool:
        """One round trip on a pooled connection. Never raises into the route."""
        try:
            async with self._pool.connection(timeout=self._timeout) as connection:
                await connection.execute("SELECT 1")
            return True
        except Exception as exc:  # noqa: BLE001 - any failure means "not ready"
            logger.info(
                "database_probe_failed",
                extra={"event": "database_probe_failed", "code": type(exc).__name__},
            )
            return False
