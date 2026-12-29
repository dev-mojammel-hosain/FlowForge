"""Timestamped observation pipeline (B13).

F-015 proves representative frames, ordered visual segments and an optional
narration track over a real silent clip, then a narrated clip and an audio-only
source show what is available and what is not. All decoding is local FFmpeg;
OCR here uses a local fixture command because Tesseract is not provisioned, and
the evidence records that distinction.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import AsyncIterator, Callable

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app import analysis, observation
from app.config import Settings
from app.main import create_app

from .conftest import mint_access_token, seed_workspace
from .test_sources import bearer, make_verified

ROOT = Path(__file__).resolve().parents[3]
FFMPEG = ROOT / "data" / "offline" / "bin" / "ffmpeg.exe"


@pytest.fixture(scope="module")
def clips(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path | str]:
    assert FFMPEG.is_file(), "the pinned FFmpeg build must be provisioned"
    ffmpeg = str(FFMPEG)
    base = tmp_path_factory.mktemp("clips")
    silent, narrated, audio, bad = base / "silent.mp4", base / "narrated.mp4", base / "audio.m4a", base / "bad.bin"
    colors = [
        "-f", "lavfi", "-i", "color=c=black:s=320x180:r=10:d=3",
        "-f", "lavfi", "-i", "color=c=white:s=320x180:r=10:d=3",
        "-f", "lavfi", "-i", "color=c=0x102040:s=320x180:r=10:d=3",
    ]
    concat = ["-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]"]
    subprocess.run(
        [ffmpeg, *colors, *concat, "-c:v", "mpeg4", "-q:v", "3", "-y", str(silent)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            ffmpeg, *colors, "-f", "lavfi", "-i", "sine=frequency=440:duration=9",
            *concat, "-map", "3:a", "-c:v", "mpeg4", "-q:v", "3", "-c:a", "aac", "-shortest",
            "-y", str(narrated),
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [ffmpeg, "-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-c:a", "aac", "-y", str(audio)],
        check=True,
        capture_output=True,
    )
    bad.write_bytes(b"this is not a media stream " * 200)
    return {"silent": silent, "narrated": narrated, "audio": audio, "bad": bad, "ffmpeg": ffmpeg}


@pytest.fixture()
def pipeline_factory(
    tmp_path: Path, api_settings: Settings, clips: dict[str, Path | str]
) -> Callable[..., contextlib.AbstractAsyncContextManager[tuple[httpx.AsyncClient, Settings]]]:
    @contextlib.asynccontextmanager
    async def factory(**updates: object) -> AsyncIterator[tuple[httpx.AsyncClient, Settings]]:
        settings = api_settings.model_copy(
            update={
                "media_root": str(tmp_path / "media"),
                "analysis_provider": "pipeline",
                "ffmpeg_path": str(clips["ffmpeg"]),
                "analysis_ocr_command": None,
                **updates,
            }
        )
        app = create_app(settings)
        transport = httpx.ASGITransport(app=app)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
                yield http, settings

    return factory


async def upload_and_analyse(
    api: httpx.AsyncClient,
    dsn: str,
    signing_key: ec.EllipticCurvePrivateKey,
    clip: Path,
    *,
    key: str,
    workspace_id: uuid.UUID | None = None,
    owner_id: uuid.UUID | None = None,
) -> dict[str, object]:
    workspace_id = workspace_id or uuid.uuid4()
    owner_id = owner_id or uuid.uuid4()
    seed_workspace(dsn, workspace_id=workspace_id, owner_id=owner_id, name="Observation Workspace")
    token = mint_access_token(signing_key, user_id=owner_id)
    assert (await api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200
    asset = await make_verified(api, token, workspace_id, clip.read_bytes())
    approved = await api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset['asset_id']}/approve-preview",
        json={"source_generation": 1, "plan_revision": 1, "render_sha256": asset["sha256"]},
        headers=bearer(token),
    )
    assert approved.status_code == 200, approved.text
    granted = await api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset['asset_id']}/consents",
        json={"decision": "grant", "purpose": "analysis"},
        headers=bearer(token),
    )
    assert granted.status_code == 200, granted.text
    created = await api.post(
        f"/api/v1/workspaces/{workspace_id}/analyses",
        json={"asset_id": asset["asset_id"], "stage": "observation", "questions": []},
        headers={**bearer(token), "Idempotency-Key": key},
    )
    return {
        "workspace_id": workspace_id,
        "owner_id": owner_id,
        "asset_id": asset["asset_id"],
        "token": token,
        "created": created,
    }


async def run_pipeline(
    dsn: str, settings: Settings, context: dict[str, object], *, worker: str = "pipeline-worker"
) -> analysis.RunReport:
    analysis_id = uuid.UUID(context["created"].json()["analysis_id"])  # type: ignore[union-attr]
    adapter = analysis.PipelineObservationAdapter(settings, workspace_id=context["workspace_id"])  # type: ignore[arg-type]
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as connection:
        return await analysis.run_analysis(
            connection,
            workspace_id=context["workspace_id"],  # type: ignore[arg-type]
            analysis_id=analysis_id,
            adapter=adapter,
            worker_id=worker,
        )


def asset_root(settings: Settings, locator: str) -> Path:
    return Path(settings.media_root).resolve() / locator


async def test_f015_observation_timeline(
    pipeline_factory: Callable[..., contextlib.AbstractAsyncContextManager[tuple[httpx.AsyncClient, Settings]]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    clips: dict[str, Path | str],
) -> None:
    """F-015 · real frames, ordered visual timeline and valid empty speech."""
    async with pipeline_factory() as (api, settings):
        context = await upload_and_analyse(api, tenant_db, signing_key, clips["silent"], key="silent-1")  # type: ignore[arg-type]
        created = context["created"]
        assert created.status_code == 201, created.text  # type: ignore[union-attr]
        body = created.json()  # type: ignore[union-attr]
        assert body["duration_ms"] == 9000
        assert len(body["segments"]) == 1  # a nine-second core

        report = await run_pipeline(tenant_db, settings, context)
        assert report.state == "completed", report

        timeline = (
            await api.get(
                f"/api/v1/workspaces/{context['workspace_id']}/assets/{context['asset_id']}/timeline",
                headers=bearer(str(context["token"])),
            )
        ).json()
        assert timeline["state"] == "completed"
        assert timeline["duration_ms"] == 9000
        assert timeline["track_availability"]["visual"] == "available"
        assert timeline["track_availability"]["speech"] == "empty"
        segments = timeline["segments"]
        assert len(segments) >= 3, "a nine-second clip with two cuts needs representative frames"
        assert [segment["segment_index"] for segment in segments] == sorted(
            segment["segment_index"] for segment in segments
        )
        assert all(segment["track"] == "visual" for segment in segments)
        assert all(0 <= segment["abs_start_ms"] < segment["abs_end_ms"] <= 9000 for segment in segments)
        assert len({segment["abs_start_ms"] for segment in segments}) == len(segments)
        # Hand labels: the concatenated colours cut at 3 s and 6 s.
        starts = [segment["abs_start_ms"] for segment in segments]
        assert any(2200 <= start <= 3800 for start in starts), starts
        assert any(5200 <= start <= 6800 for start in starts), starts

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            row = await (
                await connection.execute(
                    "SELECT locator FROM app.assets WHERE id = %s", (context["asset_id"],)
                )
            ).fetchone()
        root = asset_root(settings, row[0])
        for segment in segments:
            assert segment["frame_ref"], "every visual segment must reference its frame"
            assert (root / segment["frame_ref"]).is_file()
            assert 0 < (root / segment["frame_ref"]).stat().st_size

        first = segments[0]["segment_id"]
        detail = (
            await api.get(
                f"/api/v1/workspaces/{context['workspace_id']}/assets/{context['asset_id']}/segments/{first}",
                headers=bearer(str(context["token"])),
            )
        ).json()
        assert detail["evidence_type"] == "frame"
        assert detail["abs_start_ms"] == segments[0]["abs_start_ms"]
        assert detail["observations"][0]["evidence_type"] == "frame"
        assert detail["masked_text"] is None

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            checkpoint = await (
                await connection.execute(
                    """
                    SELECT detail FROM app.analysis_checkpoints
                    WHERE stage = 'completed' ORDER BY recorded_at DESC LIMIT 1
                    """
                )
            ).fetchone()
        assert checkpoint is not None
        assert checkpoint[0]["simulated"] is False
        assert checkpoint[0]["observations"] >= 3


async def test_narrated_clip_keeps_speech_honest(
    pipeline_factory: Callable[..., contextlib.AbstractAsyncContextManager[tuple[httpx.AsyncClient, Settings]]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    clips: dict[str, Path | str],
) -> None:
    async with pipeline_factory() as (api, settings):
        context = await upload_and_analyse(api, tenant_db, signing_key, clips["narrated"], key="narrated-1")  # type: ignore[arg-type]
        assert context["created"].status_code == 201, context["created"].text  # type: ignore[union-attr]
        report = await run_pipeline(tenant_db, settings, context)
        assert report.state == "completed"
        timeline = (
            await api.get(
                f"/api/v1/workspaces/{context['workspace_id']}/assets/{context['asset_id']}/timeline",
                headers=bearer(str(context["token"])),
            )
        ).json()
        assert timeline["track_availability"]["visual"] == "available"
        # An audio stream exists, but whisper.cpp is not provisioned: unavailable, not invented.
        assert timeline["track_availability"]["speech"] == "unavailable"
        assert [segment["track"] for segment in timeline["segments"]] == [
            "visual" for _ in timeline["segments"]
        ]
        assert len(timeline["segments"]) >= 3


async def test_audio_only_source_stops_as_unsupported(
    pipeline_factory: Callable[..., contextlib.AbstractAsyncContextManager[tuple[httpx.AsyncClient, Settings]]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    clips: dict[str, Path | str],
) -> None:
    async with pipeline_factory() as (api, settings):
        context = await upload_and_analyse(api, tenant_db, signing_key, clips["audio"], key="audio-1")  # type: ignore[arg-type]
        created = context["created"]
        assert created.status_code == 201, created.text  # type: ignore[union-attr]
        report = await run_pipeline(tenant_db, settings, context)
        assert report.state == "unavailable"
        analysis_id = created.json()["analysis_id"]  # type: ignore[union-attr]
        coverage = (
            await api.get(
                f"/api/v1/workspaces/{context['workspace_id']}/analyses/{analysis_id}/coverage",
                headers=bearer(str(context["token"])),
            )
        ).json()
        assert coverage["failures"][0]["error_code"] == "unsupported_stream"
        timeline = (
            await api.get(
                f"/api/v1/workspaces/{context['workspace_id']}/assets/{context['asset_id']}/timeline",
                headers=bearer(str(context["token"])),
            )
        ).json()
        assert timeline["state"] == "unavailable"
        assert timeline["segments"] == []
        tracks = {track["track"]: track["availability"] for track in timeline["tracks"]}
        assert tracks["visual"] == "unavailable"


async def test_undecodable_source_is_refused_before_a_job(
    pipeline_factory: Callable[..., contextlib.AbstractAsyncContextManager[tuple[httpx.AsyncClient, Settings]]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    clips: dict[str, Path | str],
) -> None:
    async with pipeline_factory() as (api, _settings):
        context = await upload_and_analyse(api, tenant_db, signing_key, clips["bad"], key="bad-1")  # type: ignore[arg-type]
        created = context["created"]
        assert created.status_code == 409, created.text  # type: ignore[union-attr]
        assert created.json()["error"]["code"] == "duration_unavailable"  # type: ignore[union-attr]
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            count = await (
                await connection.execute(
                    "SELECT count(*) FROM app.analyses WHERE asset_id = %s", (context["asset_id"],)
                )
            ).fetchone()
        assert count == (0,)


async def test_timeline_guard_scope_and_paging(
    pipeline_factory: Callable[..., contextlib.AbstractAsyncContextManager[tuple[httpx.AsyncClient, Settings]]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    clips: dict[str, Path | str],
) -> None:
    async with pipeline_factory() as (api, settings):
        context = await upload_and_analyse(api, tenant_db, signing_key, clips["silent"], key="guard-1")  # type: ignore[arg-type]
        assert (await run_pipeline(tenant_db, settings, context)).state == "completed"
        workspace_id, asset_id = context["workspace_id"], context["asset_id"]
        token = str(context["token"])
        viewer_id = uuid.uuid4()
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            await connection.execute(
                "INSERT INTO auth.users (id, email) VALUES (%s, %s)",
                (viewer_id, f"viewer-{viewer_id.hex[:6]}@example.test"),
            )
            await connection.execute(
                "INSERT INTO app.memberships (workspace_id, user_id, role) VALUES (%s, %s, 'viewer')",
                (workspace_id, viewer_id),
            )
        viewer_token = mint_access_token(signing_key, user_id=viewer_id)
        assert (await api.post("/api/v1/session/open", headers=bearer(viewer_token))).status_code == 200
        url = f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/timeline"
        assert (await api.get(url, headers=bearer(viewer_token))).status_code == 200

        outsider_id = uuid.uuid4()
        seed_workspace(
            tenant_db, workspace_id=uuid.uuid4(), owner_id=outsider_id, name="Other Workspace"
        )
        outsider_token = mint_access_token(signing_key, user_id=outsider_id)
        assert (await api.post("/api/v1/session/open", headers=bearer(outsider_token))).status_code == 200
        foreign = await api.get(url, headers=bearer(outsider_token))
        assert foreign.status_code == 404
        assert foreign.json()["error"]["code"] == "not_found"

        first_page = (await api.get(url, params={"limit": 1}, headers=bearer(token))).json()
        assert len(first_page["segments"]) == 1
        assert first_page["next_cursor"] is not None
        second_page = (
            await api.get(url, params={"limit": 1, "cursor": first_page["next_cursor"]}, headers=bearer(token))
        ).json()
        assert second_page["segments"][0]["segment_index"] > first_page["segments"][0]["segment_index"]

        missing = await api.get(
            url.replace("/timeline", f"/segments/{uuid.uuid4()}"), headers=bearer(token)
        )
        assert missing.status_code == 404

        withdrawn = await api.post(
            f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/consents",
            json={"decision": "withdraw", "purpose": "analysis"},
            headers=bearer(token),
        )
        assert withdrawn.status_code == 200
        blocked = await api.get(url, headers=bearer(token))
        assert blocked.status_code == 403
        assert blocked.json()["error"]["code"] == "consent_required"


async def test_ocr_pipeline_masks_text(
    pipeline_factory: Callable[..., contextlib.AbstractAsyncContextManager[tuple[httpx.AsyncClient, Settings]]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    clips: dict[str, Path | str],
    tmp_path: Path,
) -> None:
    script = tmp_path / "ocr_fixture.py"
    script.write_text("print('Contact a@b.com reference 123456789')\n", encoding="utf-8")
    command = f'"{sys.executable}" "{script}" "{{image}}"'
    async with pipeline_factory(analysis_ocr_command=command) as (api, settings):
        context = await upload_and_analyse(api, tenant_db, signing_key, clips["silent"], key="ocr-1")  # type: ignore[arg-type]
        assert (await run_pipeline(tenant_db, settings, context)).state == "completed"
        timeline = (
            await api.get(
                f"/api/v1/workspaces/{context['workspace_id']}/assets/{context['asset_id']}/timeline",
                headers=bearer(str(context["token"])),
            )
        ).json()
        assert timeline["track_availability"]["text"] == "available"
        text_segments = [segment for segment in timeline["segments"] if segment["track"] == "text"]
        assert text_segments, "each representative frame with text yields a text segment"
        masked = text_segments[0]["masked_text"]
        assert masked is not None
        assert "[email]" in masked and "[number]" in masked
        assert "a@b.com" not in masked and "123456789" not in masked
        detail = (
            await api.get(
                f"/api/v1/workspaces/{context['workspace_id']}/assets/{context['asset_id']}/segments/{text_segments[0]['segment_id']}",
                headers=bearer(str(context["token"])),
            )
        ).json()
        assert detail["observations"][0]["text_masked"] == masked
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            locator = await (
                await connection.execute(
                    "SELECT locator FROM app.assets WHERE id = %s", (context["asset_id"],)
                )
            ).fetchone()
        root = asset_root(settings, locator[0])
        assert (root / text_segments[0]["frame_ref"]).is_file()
        assert (root / detail["observations"][0]["raw_ref"]).is_file()
