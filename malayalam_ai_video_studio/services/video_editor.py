"""FFmpeg editing: fit clips to narration, join, mix audio, burn subtitles, export MP4."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Callable

from utils.ffmpeg_utils import run_ffmpeg

log = logging.getLogger(__name__)

FONT_EXTENSIONS = {".ttf", ".otf", ".ttc"}


def fit_clip(src: Path | None, dst: Path, duration: float, width: int, height: int, fps: int) -> Path:
    """Scale/crop ``src`` to the frame, loop or trim to ``duration``, drop audio.

    With no source clip a plain dark frame is rendered so the edit never fails.
    """
    vf = (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
          f"crop={width}:{height},setsar=1,fps={fps},format=yuv420p")
    if src and Path(src).exists():
        inputs = ["-stream_loop", "-1", "-i", str(src)]
    else:
        inputs = ["-f", "lavfi", "-i", f"color=c=0x111111:s={width}x{height}:r={fps}"]
    run_ffmpeg([*inputs, "-t", f"{duration:.3f}", "-vf", vf, "-an",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(dst)])
    return dst


def fit_audio(src: Path | None, dst: Path, duration: float) -> Path:
    """Convert narration to 44.1 kHz stereo WAV padded with silence to ``duration``."""
    if src and Path(src).exists():
        inputs = ["-i", str(src)]
        af = ["-af", "apad"]
    else:
        inputs = ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
        af = []
    run_ffmpeg([*inputs, *af, "-t", f"{duration:.3f}", "-ar", "44100", "-ac", "2",
                "-c:a", "pcm_s16le", str(dst)])
    return dst


def concat_files(files: list[Path], dst: Path) -> Path:
    """Join files with identical codecs using the concat demuxer (no re-encode)."""
    list_file = dst.with_suffix(".txt")
    lines = []
    for f in files:
        safe = str(Path(f).resolve()).replace("\\", "/").replace("'", r"'\''")
        lines.append(f"file '{safe}'")
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", str(dst)])
    return dst


def _fonts_dir_arg(fonts_dir: Path | None, cwd: Path) -> str:
    if not fonts_dir or not fonts_dir.is_dir():
        return ""
    if not any(p.suffix.lower() in FONT_EXTENSIONS for p in fonts_dir.iterdir()):
        return ""
    try:
        rel = os.path.relpath(fonts_dir, cwd).replace("\\", "/")
    except ValueError:  # different drive on Windows
        return ""
    return f":fontsdir={rel}"


def build_final_command(video: Path, narration: Path, out: Path, total: float,
                        subtitles_name: str | None, fonts_arg: str = "",
                        music: Path | None = None, music_volume: float = 0.15) -> list[str]:
    """ffmpeg args for the final render (paths absolute; subtitles relative to cwd)."""
    args = ["-i", str(video), "-i", str(narration)]
    if music:
        args += ["-stream_loop", "-1", "-i", str(music)]

    vchain = f"[0:v]ass={subtitles_name}{fonts_arg}[v]" if subtitles_name else "[0:v]null[v]"
    if music:
        achain = (f"[1:a]asplit=2[n1][n2];[2:a]volume={music_volume:.2f}[m];"
                  f"[m][n1]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck];"
                  f"[n2][duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]")
    else:
        achain = "[1:a]anull[a]"

    args += ["-filter_complex", f"{vchain};{achain}", "-map", "[v]", "-map", "[a]",
             "-t", f"{total:.3f}",
             "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
    return args


def render_video(scenes_media: list[tuple[Path | None, Path | None, float]], work_dir: Path,
                 out_path: Path, width: int, height: int, fps: int,
                 ass_path: Path | None = None, fonts_dir: Path | None = None,
                 music: Path | None = None, music_volume: float = 0.15,
                 progress: Callable[[str, float], None] | None = None) -> Path:
    """Render the final video.

    ``scenes_media``: list of (clip_path, audio_path, scene_seconds).
    """
    def report(msg: str, frac: float) -> None:
        log.info(msg)
        if progress:
            progress(msg, frac)

    work_dir.mkdir(parents=True, exist_ok=True)
    n = len(scenes_media)
    if n == 0:
        raise ValueError("No scenes to render.")

    video_parts, audio_parts = [], []
    for i, (clip, audio, seconds) in enumerate(scenes_media):
        report(f"Preparing scene {i + 1}/{n}", 0.7 * i / n)
        video_parts.append(fit_clip(clip, work_dir / f"scene_{i:02d}.mp4", seconds, width, height, fps))
        audio_parts.append(fit_audio(audio, work_dir / f"scene_{i:02d}.wav", seconds))

    report("Joining scenes", 0.72)
    video = concat_files(video_parts, work_dir / "video_joined.mp4")
    narration = concat_files(audio_parts, work_dir / "narration.wav")
    total = sum(s for _, _, s in scenes_media)

    report("Mixing audio, burning subtitles and exporting", 0.8)
    cwd = ass_path.parent if ass_path else work_dir
    args = build_final_command(
        video.resolve(), narration.resolve(), out_path.resolve(), total,
        subtitles_name=ass_path.name if ass_path else None,
        fonts_arg=_fonts_dir_arg(fonts_dir, cwd) if ass_path else "",
        music=music.resolve() if music else None, music_volume=music_volume,
    )
    run_ffmpeg(args, cwd=cwd)
    report("Done", 1.0)
    return out_path
