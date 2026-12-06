"""Thin wrappers around the ffmpeg / ffprobe command-line tools."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)


class FFmpegError(RuntimeError):
    pass


def ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def ensure_ffmpeg() -> None:
    if not ffmpeg_available():
        raise FFmpegError(
            "FFmpeg/ffprobe not found on PATH. Install it "
            "(Ubuntu: sudo apt install ffmpeg, macOS: brew install ffmpeg, "
            "Windows: winget install Gyan.FFmpeg)."
        )


def run_ffmpeg(args: list, timeout: float | None = 1800, cwd: str | Path | None = None) -> None:
    """Run ``ffmpeg -y -hide_banner <args>``; raise FFmpegError with stderr tail.

    ``cwd`` lets filters such as ``ass=`` use a plain relative filename, which
    avoids filter-graph escaping problems with unusual paths.
    """
    ensure_ffmpeg()
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *map(str, args)]
    log.debug("ffmpeg %s", " ".join(cmd[1:]))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-15:])
        raise FFmpegError(f"ffmpeg failed (exit {proc.returncode}):\n{tail}")


def probe_duration(path: str | Path) -> float:
    ensure_ffmpeg()
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise FFmpegError(f"ffprobe failed for {path}: {proc.stderr.strip()}")
    try:
        return float(json.loads(proc.stdout)["format"]["duration"])
    except (KeyError, ValueError, TypeError) as exc:
        raise FFmpegError(f"Could not read duration of {path}") from exc

