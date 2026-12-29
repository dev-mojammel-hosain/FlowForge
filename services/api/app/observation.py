"""Timestamped observation pipeline over approved local media.

A window is decoded with FFmpeg, scene changes and regular anchors choose a
bounded frame set, and each frame becomes an ordered visual segment with an
absolute source interval. OCR runs only when a local command is configured; a
silent clip is a valid empty speech track, and a file without a decodable video
stream stops as unsupported instead of yielding invented frames. The guard is
rechecked before decoding and again before promotion.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import shlex
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg import AsyncConnection, AsyncCursor
from psycopg.types.json import Jsonb

from . import accounts, decoder, media, sources

OCR_PSM = "6"


class PipelineUnavailable(Exception):
    """A real capability gap; the window stops visibly with this code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class WindowSource:
    path: Path
    locator: str
    generation: int
    sha256: str
    epoch: int


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


async def guarded_source(
    connection: AsyncConnection, settings: Any, workspace_id: uuid.UUID, asset_id: uuid.UUID
) -> WindowSource:
    """Recheck the verified source, its approval and its analysis consent."""
    row = await _one(
        connection,
        """
        SELECT a.locator, a.generation, a.sha256, a.state, e.epoch, p.state, c.state
        FROM app.assets a
        JOIN app.recording_epochs e ON e.asset_id = a.id AND e.workspace_id = a.workspace_id
        LEFT JOIN app.preview_approvals p ON p.asset_id = a.id AND p.workspace_id = a.workspace_id
        LEFT JOIN app.consent_grants c ON c.asset_id = a.id AND c.workspace_id = a.workspace_id
          AND c.purpose = 'analysis'
        WHERE a.workspace_id = %s AND a.id = %s
        ORDER BY e.epoch DESC LIMIT 1
        """,
        (workspace_id, asset_id),
    )
    if row is None or row[3] != "verified" or row[2] is None or row[1] is None:
        raise PipelineUnavailable("source_not_verified", "The verified source is not available.")
    if row[5] != "active":
        raise PipelineUnavailable("approval_required", "The preview is not approved.")
    if row[6] != "active":
        raise PipelineUnavailable("consent_required", "Analysis consent is not active.")
    path = media.asset_directory(settings, row[0]) / f"epoch-{int(row[4])}" / "source.bin"
    if not path.is_file():
        raise PipelineUnavailable("source_missing", "The verified bytes are missing on disk.")
    return WindowSource(
        path=path,
        locator=str(row[0]),
        generation=int(row[1]),
        sha256=str(row[2]),
        epoch=int(row[4]),
    )


def _ocr_command(settings: Any) -> str | None:
    configured = getattr(settings, "analysis_ocr_command", None) or getattr(settings, "tesseract_path", None)
    if configured:
        return str(configured)
    return shutil.which("tesseract")


def _ocr_frame(command: str, image: Path) -> str:
    """Run the configured local OCR; a tesseract binary gets its usual flags."""
    if "{image}" in command:
        argv = [part.replace("{image}", str(image)) for part in shlex.split(command)]
        result = subprocess.run(argv, capture_output=True, timeout=60, check=False)
    else:
        base = [command, str(image)]
        if Path(command).name.lower().startswith("tesseract"):
            base += ["stdout", "-l", "eng", "--psm", OCR_PSM]
        result = subprocess.run(base, capture_output=True, timeout=60, check=False)
    if result.returncode != 0:
        raise PipelineUnavailable("ocr_failed", "The local OCR command failed.")
    return result.stdout.decode("utf-8", "replace")


def _segment_id(analysis_id: uuid.UUID, track: str, index: int) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/segment/{analysis_id}/{track}/{index}")


def _observation_id(segment_id: uuid.UUID, index: int) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/observation/{segment_id}/{index}")


async def _insert_segment(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    asset_id: uuid.UUID,
    generation: int,
    index: int,
    track: str,
    modality: str,
    task: str,
    evidence_type: str,
    core_start_ms: int,
    core_end_ms: int,
    abs_start_ms: int,
    abs_end_ms: int,
    frame_ref: str | None,
    masked_text: str | None,
    raw_ref: str | None,
    manifest_id: uuid.UUID | None,
) -> uuid.UUID:
    segment_id = _segment_id(analysis_id, track, index)
    await connection.execute(
        """
        INSERT INTO app.segments
          (id, workspace_id, analysis_id, asset_id, asset_generation, segment_index, track, modality,
           task, evidence_type, core_start_ms, core_end_ms, abs_start_ms, abs_end_ms,
           frame_ref, masked_text, raw_ref, model_manifest_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (analysis_id, track, segment_index) DO NOTHING
        """,
        (
            segment_id,
            workspace_id,
            analysis_id,
            asset_id,
            generation,
            index,
            track,
            modality,
            task,
            evidence_type,
            core_start_ms,
            core_end_ms,
            abs_start_ms,
            abs_end_ms,
            frame_ref,
            masked_text,
            raw_ref,
            manifest_id,
        ),
    )
    return segment_id


async def _insert_observation(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    segment_id: uuid.UUID,
    index: int,
    task: str,
    evidence_type: str,
    text_masked: str | None,
    raw_ref: str | None,
    manifest_id: uuid.UUID | None = None,
) -> None:
    await connection.execute(
        """
        INSERT INTO app.observations
          (id, workspace_id, analysis_id, segment_id, observation_index, task, evidence_type,
           text_masked, boxes, raw_ref, model_manifest_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, '[]'::jsonb, %s, %s)
        ON CONFLICT (segment_id, observation_index) DO NOTHING
        """,
        (
            _observation_id(segment_id, index),
            workspace_id,
            analysis_id,
            segment_id,
            index,
            task,
            evidence_type,
            text_masked,
            raw_ref,
            manifest_id,
        ),
    )


async def process_window(
    connection: AsyncConnection,
    settings: Any,
    *,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    asset_id: uuid.UUID,
    window_index: int,
    core_start_ms: int,
    core_end_ms: int,
    manifest_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Decode one window and promote ordered segments after a second guard."""
    started = time.perf_counter()
    source = await guarded_source(connection, settings, workspace_id, asset_id)
    ffmpeg = decoder.resolve_ffmpeg(settings)
    if ffmpeg is None:
        raise PipelineUnavailable("decoder_unavailable", "No local FFmpeg build is provisioned.")
    streams = await asyncio.to_thread(decoder.probe_media, ffmpeg, source.path)
    if not streams.has_video:
        raise PipelineUnavailable("unsupported_stream", "The source has no decodable video stream.")
    cuts = await asyncio.to_thread(decoder.scene_cuts, ffmpeg, source.path, core_start_ms, core_end_ms)
    times = decoder.plan_frame_times(core_start_ms, core_end_ms, cuts)
    asset_dir = media.asset_directory(settings, source.locator)
    frames_dir = asset_dir / "analysis" / str(analysis_id) / f"window-{window_index:04d}"
    frames: list[tuple[int, Path]] = []
    seen: set[int] = set()
    for ordinal, at_ms in enumerate(times):
        destination = frames_dir / f"frame-{ordinal:02d}.png"
        pts = await asyncio.to_thread(decoder.extract_frame, ffmpeg, source.path, at_ms, destination)
        if pts is None or pts in seen:
            continue
        if pts < core_start_ms - 1000 or pts > core_end_ms:
            continue
        seen.add(pts)
        frames.append((pts, destination))
    if not frames:
        raise PipelineUnavailable("no_frames", "The decoder returned no frame inside this window.")
    frames.sort()
    intervals: list[tuple[int, int, Path]] = []
    for position, (pts, destination) in enumerate(frames):
        start = min(max(pts, core_start_ms), core_end_ms - 1)
        following = frames[position + 1][0] if position + 1 < len(frames) else core_end_ms
        end = min(core_end_ms, max(start + 1, following))
        intervals.append((start, end, destination))
    return await _promote(
        connection,
        settings,
        source=source,
        streams=streams,
        intervals=intervals,
        workspace_id=workspace_id,
        analysis_id=analysis_id,
        asset_id=asset_id,
        window_index=window_index,
        core_start_ms=core_start_ms,
        core_end_ms=core_end_ms,
        manifest_id=manifest_id,
        started=started,
    )


async def _promote(
    connection: AsyncConnection,
    settings: Any,
    *,
    source: WindowSource,
    streams: decoder.MediaStreams,
    intervals: list[tuple[int, int, Path]],
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    asset_id: uuid.UUID,
    window_index: int,
    core_start_ms: int,
    core_end_ms: int,
    manifest_id: uuid.UUID | None,
    started: float,
) -> dict[str, Any]:
    """Recheck the guard, then write ordered segments and their observations."""
    await guarded_source(connection, settings, workspace_id, asset_id)
    asset_dir = media.asset_directory(settings, source.locator)
    ocr = _ocr_command(settings)
    text_track = "unavailable"
    promoted: list[dict[str, Any]] = []
    for position, (start, end, destination) in enumerate(intervals):
        index = window_index * 16 + position
        frame_ref = destination.relative_to(asset_dir).as_posix()
        segment_id = await _insert_segment(
            connection,
            workspace_id=workspace_id,
            analysis_id=analysis_id,
            asset_id=asset_id,
            generation=source.generation,
            index=index,
            track="visual",
            modality="frame",
            task="scene",
            evidence_type="frame",
            core_start_ms=core_start_ms,
            core_end_ms=core_end_ms,
            abs_start_ms=start,
            abs_end_ms=end,
            frame_ref=frame_ref,
            masked_text=None,
            raw_ref=frame_ref,
            manifest_id=manifest_id,
        )
        await _insert_observation(
            connection,
            workspace_id=workspace_id,
            analysis_id=analysis_id,
            segment_id=segment_id,
            index=0,
            task="scene",
            evidence_type="frame",
            text_masked=None,
            raw_ref=frame_ref,
            manifest_id=manifest_id,
        )
        promoted.append({"start_ms": start, "end_ms": end, "frame_ref": frame_ref})
        if ocr is None:
            continue
        raw_text = await asyncio.to_thread(_ocr_frame, ocr, destination)
        if raw_text.strip():
            text_track = "available"
            masked = decoder.redact(raw_text)
            raw_file = destination.with_suffix(".ocr.txt")
            raw_file.write_text(raw_text[:10_000], encoding="utf-8")
            raw_ref = raw_file.relative_to(asset_dir).as_posix()
            text_segment = await _insert_segment(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                asset_id=asset_id,
                generation=source.generation,
                index=index,
                track="text",
                modality="ocr",
                task="ocr",
                evidence_type="text",
                core_start_ms=core_start_ms,
                core_end_ms=core_end_ms,
                abs_start_ms=start,
                abs_end_ms=end,
                frame_ref=frame_ref,
                masked_text=masked,
                raw_ref=raw_ref,
                manifest_id=manifest_id,
            )
            await _insert_observation(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                segment_id=text_segment,
                index=0,
                task="ocr",
                evidence_type="text",
                text_masked=masked,
                raw_ref=raw_ref,
                manifest_id=manifest_id,
            )
        elif text_track == "unavailable":
            text_track = "empty"

    availability = {
        "visual": "available",
        "text": text_track,
        "speech": "empty" if not streams.has_audio else "unavailable",
    }
    await connection.execute(
        """
        UPDATE app.analyses
        SET track_availability = track_availability || %s::jsonb,
            model_manifest_id = coalesce(model_manifest_id, %s),
            updated_at = now()
        WHERE workspace_id = %s AND id = %s
        """,
        (Jsonb(availability), manifest_id, workspace_id, analysis_id),
    )
    return {
        "frames": len(promoted),
        "tracks": availability,
        "streams": {
            "video_codec": streams.video_codec,
            "audio_codec": streams.audio_codec,
            "width": streams.width,
            "height": streams.height,
            "duration_ms": streams.duration_ms,
        },
        "observations": promoted,
        "latency_ms": int(round((time.perf_counter() - started) * 1000)),
    }


async def timeline(
    connection: AsyncConnection,
    settings: Any,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    *,
    after: int | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Bounded ordered timeline over the latest analysis for one asset."""
    if await accounts._membership_role(connection, workspace_id, user_id) is None:
        raise media.MediaError(404, "not_found", "Recording not found.")
    guard = await sources.source_guard(
        connection, settings, user_id, workspace_id, asset_id, purpose="analysis"
    )
    analysis = await _one(
        connection,
        """
        SELECT id, revision, state, track_availability, model_manifest_id, duration_ms
        FROM app.analyses WHERE workspace_id = %s AND asset_id = %s
        ORDER BY revision DESC LIMIT 1
        """,
        (workspace_id, asset_id),
    )
    if analysis is None:
        raise media.MediaError(404, "analysis_missing", "No analysis exists for this recording.")
    bounded = max(1, min(int(limit), 100))
    rows = await _all(
        connection,
        """
        SELECT id, segment_index, track, modality, task, evidence_type, abs_start_ms, abs_end_ms,
               frame_ref, masked_text
        FROM app.segments
        WHERE workspace_id = %s AND analysis_id = %s AND segment_index > %s
        ORDER BY segment_index
        LIMIT %s
        """,
        (workspace_id, analysis[0], -1 if after is None else int(after), bounded + 1),
    )
    page = rows[:bounded]
    next_cursor = int(page[-1][1]) if len(rows) > bounded and page else None
    counts = {
        str(track): int(count)
        for track, count in await _all(
            connection,
            """
            SELECT track, count(*) FROM app.segments
            WHERE workspace_id = %s AND analysis_id = %s GROUP BY track
            """,
            (workspace_id, analysis[0]),
        )
    }
    availability = dict(analysis[3] or {})
    return {
        "asset_id": asset_id,
        "analysis_id": analysis[0],
        "revision": int(analysis[1]),
        "state": str(analysis[2]),
        "duration_ms": int(analysis[5]),
        "track_availability": availability,
        "model_manifest_id": analysis[4],
        "tracks": [
            {
                "track": track,
                "modality": {"visual": "frame", "text": "ocr", "speech": "narration"}[track],
                "segments": counts.get(track, 0),
                "availability": availability.get(track, "unavailable"),
            }
            for track in ("visual", "text", "speech")
        ],
        "media": {
            "content_url": f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/content",
            "content_type": guard.content_type,
            "range_supported": True,
        },
        "segments": [
            {
                "segment_id": row[0],
                "segment_index": int(row[1]),
                "track": row[2],
                "modality": row[3],
                "task": row[4],
                "evidence_type": row[5],
                "abs_start_ms": int(row[6]),
                "abs_end_ms": int(row[7]),
                "frame_ref": row[8],
                "masked_text": row[9],
            }
            for row in page
        ],
        "next_cursor": next_cursor,
    }


async def read_segment(
    connection: AsyncConnection,
    settings: Any,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    segment_id: uuid.UUID,
) -> dict[str, Any]:
    """One ordered segment plus its masked observations under the same guard."""
    if await accounts._membership_role(connection, workspace_id, user_id) is None:
        raise media.MediaError(404, "not_found", "Recording not found.")
    await sources.source_guard(connection, settings, user_id, workspace_id, asset_id, purpose="analysis")
    row = await _one(
        connection,
        """
        SELECT id, analysis_id, segment_index, track, modality, task, evidence_type,
               abs_start_ms, abs_end_ms, frame_ref, masked_text, model_manifest_id
        FROM app.segments
        WHERE workspace_id = %s AND asset_id = %s AND id = %s
        """,
        (workspace_id, asset_id, segment_id),
    )
    if row is None:
        raise media.MediaError(404, "not_found", "Segment not found.")
    observations = await _all(
        connection,
        """
        SELECT id, observation_index, task, evidence_type, text_masked, boxes, raw_ref, model_manifest_id
        FROM app.observations WHERE workspace_id = %s AND segment_id = %s
        ORDER BY observation_index
        """,
        (workspace_id, segment_id),
    )
    return {
        "segment_id": row[0],
        "analysis_id": row[1],
        "segment_index": int(row[2]),
        "track": row[3],
        "modality": row[4],
        "task": row[5],
        "evidence_type": row[6],
        "abs_start_ms": int(row[7]),
        "abs_end_ms": int(row[8]),
        "frame_ref": row[9],
        "masked_text": row[10],
        "model_manifest_id": row[11],
        "observations": [
            {
                "observation_id": item[0],
                "observation_index": int(item[1]),
                "task": item[2],
                "evidence_type": item[3],
                "text_masked": item[4],
                "boxes": list(item[5] or []),
                "raw_ref": item[6],
                "model_manifest_id": item[7],
            }
            for item in observations
        ],
    }
