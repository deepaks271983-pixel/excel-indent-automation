"""FFmpeg editing: fit clips to narration, join, mix audio, burn subtitles, export MP4."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from utils.ffmpeg_utils import run_ffmpeg

log = logging.getLogger(__name__)

FONT_EXTENSIONS = {".ttf", ".otf", ".ttc"}
LOGO_EXTENSIONS = ("png", "jpg", "jpeg", "webp")
LOGO_POSITIONS = ("top-right", "top-left", "bottom-right", "bottom-left")


@dataclass
class LogoOptions:
    """Logo / watermark placed on every frame."""

    path: Path
    position: str = "top-right"
    size: float = 0.15      # logo width as a fraction of the video width
    opacity: float = 0.85   # 0 = invisible, 1 = solid
    margin: float = 0.04    # gap from the edges, as a fraction of the video width

    def filter(self, input_label: str, video_width: int) -> tuple[str, str]:
        """(chain that prepares the logo as [logo], overlay x:y expression)."""
        if self.position not in LOGO_POSITIONS:
            raise ValueError(f"Unknown logo position: {self.position}")
        width = max(16, round(video_width * min(max(self.size, 0.03), 0.6)) // 2 * 2)
        alpha = min(max(self.opacity, 0.0), 1.0)
        m = round(video_width * self.margin)
        chain = (f"[{input_label}]scale={width}:-2,format=rgba,"
                 f"colorchannelmixer=aa={alpha:.2f}[logo]")
        x = f"main_w-overlay_w-{m}" if self.position.endswith("right") else f"{m}"
        y = f"main_h-overlay_h-{m}" if self.position.startswith("bottom") else f"{m}"
        return chain, f"{x}:{y}"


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
                        music: Path | None = None, music_volume: float = 0.15,
                        logo: LogoOptions | None = None, video_width: int = 1080) -> list[str]:
    """ffmpeg args for the final render (paths absolute; subtitles relative to cwd).

    Video chain: [0:v] -> logo overlay (optional) -> subtitles (optional) -> [v].
    Subtitles go last so they are never hidden behind the logo.
    """
    args = ["-i", str(video), "-i", str(narration)]
    if music:
        args += ["-stream_loop", "-1", "-i", str(music)]
    vparts, current = [], "0:v"
    if logo:
        args += ["-i", str(logo.path)]
        logo_index = 3 if music else 2
        chain, xy = logo.filter(f"{logo_index}:v", video_width)
        vparts += [chain, f"[{current}][logo]overlay={xy}:format=auto[withlogo]"]
        current = "withlogo"
    if subtitles_name:
        vparts.append(f"[{current}]ass={subtitles_name}{fonts_arg}[v]")
    else:
        vparts.append(f"[{current}]null[v]")
    vchain = ";".join(vparts)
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
                 logo: LogoOptions | None = None,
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
        logo=LogoOptions(logo.path.resolve(), logo.position, logo.size, logo.opacity, logo.margin)
        if logo else None,
        video_width=width,
    )
    run_ffmpeg(args, cwd=cwd)
    report("Done", 1.0)
    return out_path


def preview_logo(frame_source: Path | None, logo: LogoOptions, out_png: Path,
                 width: int, height: int) -> Path:
    """One still frame (from the first clip, or a dark frame) with the logo on it."""
    if frame_source and Path(frame_source).exists():
        inputs = ["-i", str(frame_source)]
    else:
        inputs = ["-f", "lavfi", "-i", f"color=c=0x333333:s={width}x{height}:d=1"]
    chain, xy = logo.filter("1:v", width)
    graph = (f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
             f"crop={width}:{height},setsar=1[bg];{chain};[bg][logo]overlay={xy}:format=auto")
    run_ffmpeg([*inputs, "-i", str(logo.path), "-filter_complex", graph, "-frames:v", "1", "-q:v", "3", str(out_png)])
    return out_png


def make_cover(frame_source: Path | None, at_seconds: float, ass_path: Path, out_jpg: Path,
               width: int, height: int, fonts_dir: Path | None = None,
               logo: LogoOptions | None = None) -> Path:
    """Cover image: one frame of a clip (or a dark frame), optional logo, title from ``ass_path``."""
    if frame_source and Path(frame_source).exists():
        inputs = ["-ss", f"{max(at_seconds, 0.0):.3f}", "-i", str(Path(frame_source).resolve())]
    else:
        inputs = ["-f", "lavfi", "-i", f"color=c=0x222222:s={width}x{height}:d=1"]
    parts = [f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
             f"crop={width}:{height},setsar=1[bg]"]
    current = "bg"
    if logo:
        inputs += ["-i", str(Path(logo.path).resolve())]
        chain, xy = logo.filter("1:v", width)
        parts += [chain, f"[bg][logo]overlay={xy}:format=auto[withlogo]"]
        current = "withlogo"
    cwd = ass_path.parent
    parts.append(f"[{current}]ass={ass_path.name}{_fonts_dir_arg(fonts_dir, cwd)}")
    run_ffmpeg([*inputs, "-filter_complex", ";".join(parts), "-frames:v", "1", "-q:v", "2",
                str(out_jpg.resolve())], cwd=cwd)
    return out_jpg
