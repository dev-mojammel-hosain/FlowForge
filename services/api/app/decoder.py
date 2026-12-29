"""Real local decoding with presentation timestamps.

FFmpeg is the only decoder. It reports the stream set and duration, detects scene
changes inside a window, and extracts a bounded set of representative frames.
Every recorded time is derived from FFmpeg's reported presentation timestamp
plus the seek offset, never from wall-clock or capture length. A file without a
decodable video stream is reported as unsupported instead of yielding invented
frames.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DURATION = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
VIDEO = re.compile(r"Stream #\d+:\d+.*?: Video:\s*([A-Za-z0-9_]+)")
AUDIO = re.compile(r"Stream #\d+:\d+.*?: Audio:\s*([A-Za-z0-9_]+)")
DIMENSIONS = re.compile(r"(\d{2,5})x(\d{2,5})")
PTS_TIME = re.compile(r"pts_time:([0-9]+(?:\.[0-9]+)?)")
ANCHOR_MS = 15_000
SCENE_THRESHOLD = "0.25"
MAX_FRAMES = 8
DEDUPE_MS = 700
SEEK_BACK_MS = 0

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
LONG_NUMBER = re.compile(r"\b\d{7,}\b")


class DecodeError(Exception):
    """A local decode failure with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class MediaStreams:
    has_video: bool
    has_audio: bool
    video_codec: str | None
    audio_codec: str | None
    width: int | None
    height: int | None
    duration_ms: int


def resolve_ffmpeg(settings: Any) -> str | None:
    configured = str(getattr(settings, "ffmpeg_path", "") or "")
    if configured and Path(configured).is_file():
        return configured
    provisioned = Path(str(getattr(settings, "analysis_tools_root", "data/offline/bin"))) / "ffmpeg.exe"
    if provisioned.is_file():
        return str(provisioned)
    try:  # the pinned wheel ships the same build the manifest records
        import imageio_ffmpeg

        executable = imageio_ffmpeg.get_ffmpeg_exe()
        if executable and Path(executable).is_file():
            return executable
    except Exception:  # noqa: BLE001 - absence is a normal unsupported state
        pass
    return shutil.which("ffmpeg")


def probe_media(ffmpeg: str, path: Path) -> MediaStreams:
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-i", str(path)],
        capture_output=True,
        timeout=30,
        check=False,
    )
    output = result.stderr.decode("utf-8", "replace")
    duration = DURATION.search(output)
    if duration is None:
        raise DecodeError("unreadable_media", "FFmpeg reported no readable duration.")
    hours, minutes, seconds = duration.groups()
    duration_ms = int(round((int(hours) * 3600 + int(minutes) * 60 + float(seconds)) * 1000))
    video = VIDEO.search(output)
    audio = AUDIO.search(output)
    size = DIMENSIONS.search(output)
    return MediaStreams(
        has_video=video is not None,
        has_audio=audio is not None,
        video_codec=video.group(1) if video else None,
        audio_codec=audio.group(1) if audio else None,
        width=int(size.group(1)) if size and video else None,
        height=int(size.group(2)) if size and video else None,
        duration_ms=duration_ms,
    )


def _run(args: list[str], timeout: int = 120) -> str:
    result = subprocess.run(args, capture_output=True, timeout=timeout, check=False)
    if result.returncode != 0 and not result.stderr:
        raise DecodeError("ffmpeg_failed", "FFmpeg did not complete the decode.")
    return result.stderr.decode("utf-8", "replace")


def scene_cuts(ffmpeg: str, path: Path, start_ms: int, end_ms: int) -> list[int]:
    """Scene timestamps inside one window, as absolute milliseconds."""
    length_ms = max(1, end_ms - start_ms)
    output = _run(
        [
            ffmpeg,
            "-hide_banner",
            "-nostdin",
            "-ss",
            f"{start_ms / 1000:.3f}",
            "-t",
            f"{length_ms / 1000:.3f}",
            "-i",
            str(path),
            "-an",
            "-vf",
            f"select='gt(scene,{SCENE_THRESHOLD})',showinfo",
            "-f",
            "null",
            "-",
        ]
    )
    cuts: list[int] = []
    for match in PTS_TIME.finditer(output):
        # A seek rebases the timestamp; the reported PTS is relative to the seek.
        absolute = start_ms + int(round(float(match.group(1)) * 1000))
        if start_ms <= absolute < end_ms:
            cuts.append(absolute)
    return cuts


def extract_frame(ffmpeg: str, path: Path, at_ms: int, destination: Path) -> int | None:
    """Write one frame and return its real absolute PTS, or None when absent."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    seek_ms = max(0, at_ms - SEEK_BACK_MS)
    output = _run(
        [
            ffmpeg,
            "-hide_banner",
            "-nostdin",
            "-ss",
            f"{seek_ms / 1000:.3f}",
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-vf",
            "showinfo",
            "-vsync",
            "0",
            "-y",
            str(destination),
        ]
    )
    if not destination.is_file() or destination.stat().st_size == 0:
        return None
    matches = PTS_TIME.findall(output)
    if not matches:
        return None
    return seek_ms + int(round(float(matches[-1]) * 1000))


def plan_frame_times(core_start_ms: int, core_end_ms: int, cuts: list[int]) -> list[int]:
    """Regular anchors plus scene changes, deduped and bounded, tail preserved."""
    candidates = list(range(core_start_ms, core_end_ms, ANCHOR_MS))[:4]
    candidates.extend(cuts[:4])
    if core_end_ms - core_start_ms > 1000:
        candidates.append(max(core_start_ms, core_end_ms - 300))
    ordered: list[int] = []
    for candidate in sorted(set(candidates)):
        if candidate < core_start_ms or candidate >= core_end_ms:
            continue
        if ordered and candidate - ordered[-1] < DEDUPE_MS:
            continue
        ordered.append(candidate)
        if len(ordered) >= MAX_FRAMES:
            break
    return ordered


def redact(text: str) -> str:
    """Deterministic masking for stored text; raw text stays in a referenced file."""
    masked = EMAIL.sub("[email]", text)
    return LONG_NUMBER.sub("[number]", masked).strip()[:2000]
