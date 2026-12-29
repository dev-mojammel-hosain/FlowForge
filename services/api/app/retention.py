"""Generation-scoped retention: durable purge queue and deadline enforcement (R05).

The API tombstone and the purge job are written in one transaction on discard, so
a crash cannot lose the obligation. This maintenance worker removes derived rows
(analyses, windows, checkpoints, segments, observations, proposals) in small
resumable pages, then the bytes of that exact generation. It never follows a
symlink or a path outside the private media root, records only counts and error
types, and retries a failed task. It runs with its own maintenance connection and
never borrows a user session.

    services/api/.venv/Scripts/python.exe -m app.retention --once --limit 10
"""
from __future__ import annotations

import argparse
import asyncio
import shutil
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from . import media
from .config import Settings

RETRY_BACKOFF_SECONDS = 60
UNSUBMITTED_RECOVERY_HOURS = 24


@dataclass
class PurgeReport:
    enqueued: int = 0
    claimed: int = 0
    completed: int = 0
    failed: int = 0
    superseded: int = 0
    analyses: int = 0
    windows: int = 0
    checkpoints: int = 0
    segments: int = 0
    observations: int = 0
    proposals: int = 0
    bytes_removed: int = 0


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


async def enqueue_due(
    connection: AsyncConnection,
    *,
    limit: int = 20,
    unsubmitted_hours: int = UNSUBMITTED_RECOVERY_HOURS,
) -> int:
    """Tombstone assets at their deadline (or idle unsubmitted uploads) and enqueue one purge each."""
    rows = await _all(
        connection,
        """
        SELECT id, workspace_id, generation, created_by, locator
        FROM app.assets
        WHERE state <> 'deleted'
          AND (
            (deletion_deadline IS NOT NULL AND deletion_deadline <= now())
            OR (state <> 'verified' AND updated_at <= now() - make_interval(hours => %s))
          )
        ORDER BY deletion_deadline NULLS LAST, created_at
        LIMIT %s
        FOR UPDATE SKIP LOCKED
        """,
        (unsubmitted_hours, limit),
    )
    for asset_id, workspace_id, generation, created_by, locator in rows:
        await connection.execute(
            "UPDATE app.assets SET state = 'deleted', version = version + 1, updated_at = now() "
            "WHERE workspace_id = %s AND id = %s",
            (workspace_id, asset_id),
        )
        await connection.execute(
            "UPDATE app.preview_approvals SET state = 'revoked', revoked_at = coalesce(revoked_at, now()) "
            "WHERE workspace_id = %s AND asset_id = %s AND state = 'active'",
            (workspace_id, asset_id),
        )
        await connection.execute(
            "UPDATE app.consent_grants SET state = 'withdrawn', withdrawn_at = coalesce(withdrawn_at, now()), "
            "revision = revision + 1 WHERE workspace_id = %s AND asset_id = %s AND state = 'active'",
            (workspace_id, asset_id),
        )
        await connection.execute(
            """
            INSERT INTO app.purge_jobs
              (workspace_id, asset_id, requested_by, locator, reason, generation, next_attempt_at)
            VALUES (%s, %s, %s, %s, 'expired', %s, now())
            ON CONFLICT (asset_id) DO UPDATE
              SET state = 'scheduled', scheduled_at = now(), completed_at = NULL, detail = '{}'::jsonb,
                  generation = excluded.generation, attempts = 0, next_attempt_at = now(),
                  updated_at = now()
            """,
            (workspace_id, asset_id, created_by, locator, int(generation)),
        )
    return len(rows)


async def _claim(connection: AsyncConnection, limit: int) -> list[tuple]:
    return await _all(
        connection,
        """
        UPDATE app.purge_jobs j
        SET state = 'running', attempts = j.attempts + 1, updated_at = now(), next_attempt_at = NULL
        WHERE j.id IN (
            SELECT id FROM app.purge_jobs
            WHERE state IN ('scheduled', 'failed')
              AND (next_attempt_at IS NULL OR next_attempt_at <= now())
            ORDER BY scheduled_at
            LIMIT %s
            FOR UPDATE SKIP LOCKED
        )
        RETURNING j.id, j.workspace_id, j.asset_id, j.locator, j.generation
        """,
        (limit,),
    )


async def _delete_analysis_page(
    connection: AsyncConnection, workspace_id: uuid.UUID, asset_id: uuid.UUID, page_size: int
) -> dict[str, int] | None:
    """Delete one page of analyses; the cascade reaches windows, checkpoints, segments, observations and proposals."""
    page = await _all(
        connection,
        "SELECT id FROM app.analyses WHERE workspace_id = %s AND asset_id = %s "
        "ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED",
        (workspace_id, asset_id, page_size),
    )
    if not page:
        return None
    ids = [row[0] for row in page]
    counts = await _one(
        connection,
        """
        SELECT (SELECT count(*) FROM app.analysis_windows WHERE workspace_id = %s AND analysis_id = ANY(%s)),
               (SELECT count(*) FROM app.analysis_checkpoints WHERE workspace_id = %s AND analysis_id = ANY(%s)),
               (SELECT count(*) FROM app.segments WHERE workspace_id = %s AND analysis_id = ANY(%s)),
               (SELECT count(*) FROM app.observations WHERE workspace_id = %s AND analysis_id = ANY(%s)),
               (SELECT count(*) FROM app.proposals WHERE workspace_id = %s AND analysis_id = ANY(%s))
        """,
        (workspace_id, ids) * 5,
    )
    await connection.execute(
        "DELETE FROM app.analyses WHERE workspace_id = %s AND id = ANY(%s)", (workspace_id, ids)
    )
    return {
        "analyses": len(ids),
        "windows": int(counts[0]),
        "checkpoints": int(counts[1]),
        "segments": int(counts[2]),
        "observations": int(counts[3]),
        "proposals": int(counts[4]),
    }


def remove_bytes(settings: Any, locator: str) -> int:
    """Remove one generation directory inside the private root; refuse symlinks and escapes."""
    if not locator:
        return 0
    root = Path(settings.media_root).resolve()
    target = media.asset_directory(settings, locator)
    if target == root or root not in target.parents:
        raise media.MediaError(400, "invalid_locator", "That storage path is outside the media volume.")
    if target.is_symlink():
        raise media.MediaError(409, "invalid_locator", "Refusing a symlinked storage path.")
    if not target.exists():
        return 0
    removed = 0
    for item in target.rglob("*"):
        if item.is_symlink():
            raise media.MediaError(409, "invalid_locator", "Refusing a symlink inside storage.")
        if item.is_file():
            try:
                removed += item.stat().st_size
            except OSError:
                continue
    shutil.rmtree(target)
    return removed


async def _fail(connection: AsyncConnection, job_id: uuid.UUID, error: Exception) -> None:
    await connection.execute(
        "UPDATE app.purge_jobs SET state = 'failed', updated_at = now(), "
        "next_attempt_at = now() + make_interval(secs => %s), "
        "detail = coalesce(detail, '{}'::jsonb) || %s WHERE id = %s",
        (RETRY_BACKOFF_SECONDS, Jsonb({"error": type(error).__name__}), job_id),
    )


async def run_purge(
    connection: AsyncConnection,
    settings: Any,
    *,
    page_size: int = 2,
    max_tasks: int = 10,
    max_pages: int = 10,
    report: PurgeReport | None = None,
) -> PurgeReport:
    """Claim due tasks, delete derived rows in pages, then the generation's bytes."""
    if report is None:
        report = PurgeReport()
    tasks = await _claim(connection, max_tasks)
    report.claimed += len(tasks)
    for job_id, workspace_id, asset_id, locator, generation in tasks:
        counts = {
            "analyses": 0,
            "windows": 0,
            "checkpoints": 0,
            "segments": 0,
            "observations": 0,
            "proposals": 0,
        }
        try:
            asset = await _one(
                connection,
                "SELECT generation FROM app.assets WHERE workspace_id = %s AND id = %s",
                (workspace_id, asset_id),
            )
            if asset is not None and int(asset[0]) != int(generation):
                await connection.execute(
                    "UPDATE app.purge_jobs SET state = 'superseded', completed_at = now(), updated_at = now(), "
                    "detail = coalesce(detail, '{}'::jsonb) || %s WHERE id = %s",
                    (Jsonb({"superseded_by_generation": int(asset[0])}), job_id),
                )
                report.superseded += 1
                continue

            for _ in range(max_pages):
                page = await _delete_analysis_page(connection, workspace_id, asset_id, page_size)
                if page is None:
                    break
                for name, value in page.items():
                    counts[name] += value

            remaining = await _one(
                connection,
                "SELECT count(*) FROM app.analyses WHERE workspace_id = %s AND asset_id = %s",
                (workspace_id, asset_id),
            )
            if int(remaining[0]) > 0:
                # Page budget spent: keep the task due, never claim the bytes are gone.
                await connection.execute(
                    "UPDATE app.purge_jobs SET state = 'scheduled', updated_at = now(), next_attempt_at = now(), "
                    "detail = coalesce(detail, '{}'::jsonb) || %s WHERE id = %s",
                    (Jsonb({"remaining_analyses": int(remaining[0])}), job_id),
                )
            else:
                removed = remove_bytes(settings, str(locator))
                report.bytes_removed += removed
                await connection.execute(
                    "UPDATE app.purge_jobs SET state = 'done', completed_at = now(), updated_at = now(), "
                    "detail = coalesce(detail, '{}'::jsonb) || %s WHERE id = %s",
                    (Jsonb({**counts, "bytes_removed": removed}), job_id),
                )
                report.completed += 1
        except Exception as error:  # noqa: BLE001 - a task failure is recorded, not hidden
            report.failed += 1
            await _fail(connection, job_id, error)
        for name, value in counts.items():
            setattr(report, name, int(getattr(report, name)) + value)
    return report


async def run_maintenance(
    connection: AsyncConnection,
    settings: Any,
    *,
    enqueue: bool = True,
    enqueue_limit: int = 20,
    page_size: int = 2,
    max_tasks: int = 10,
    max_pages: int = 10,
) -> PurgeReport:
    """Enforce deadlines, tombstone and purge due assets in one maintenance transaction."""
    report = PurgeReport()
    if enqueue:
        report.enqueued = await enqueue_due(connection, limit=enqueue_limit)
    return await run_purge(
        connection,
        settings,
        page_size=page_size,
        max_tasks=max_tasks,
        max_pages=max_pages,
        report=report,
    )


async def _main(args: argparse.Namespace) -> int:
    import json

    settings = Settings()
    async with await psycopg.AsyncConnection.connect(settings.database_url) as connection:
        async with connection.transaction():
            report = await run_maintenance(
                connection,
                settings,
                enqueue=not args.no_enqueue,
                max_tasks=args.limit,
                page_size=args.page,
            )
    print(json.dumps(asdict(report), sort_keys=True))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Enforce retention deadlines and drain the purge queue.")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--page", type=int, default=2)
    parser.add_argument("--no-enqueue", action="store_true")
    raise SystemExit(asyncio.run(_main(parser.parse_args())))

