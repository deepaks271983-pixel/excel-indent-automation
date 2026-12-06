"""Make several videos in one run: one topic per line, shared settings.

Each topic goes through the full pipeline (script -> clips -> voice ->
subtitles -> render). A failure in one topic is recorded and the batch
moves on to the next.
"""

from __future__ import annotations

import csv
import logging
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from config import Settings
from core.models import ScriptRequest, VideoProject
from core.pipeline import Pipeline
from core.project_store import ProjectStore
from services.script_generator import demo_project, generate_script

log = logging.getLogger(__name__)

MAX_TOPICS = 20
Progress = Callable[[str, float], None]
ScriptFn = Callable[[ScriptRequest, Settings], VideoProject]


@dataclass
class BatchOptions:
    script_source: str = "claude"          # "claude" or "demo" (offline sample script)
    tone: str = "informative"
    audience: str = "general Malayali audience"
    target_seconds: int = 45
    num_scenes: int = 6
    use_mock_video: bool = True
    runway_mode: str = "image_to_video"    # or "animated" (free motion graphics, no Runway)
    tts_provider: str = "gtts"
    voice_gender: str = "female"
    voice_speed: float = 1.0
    burn_subtitles: bool = True
    subtitle_max_chars: int = 22
    logo_path: str | None = None
    logo_position: str = "top-right"
    logo_size: float = 0.15
    logo_opacity: float = 0.85
    make_cover: bool = True                # cover image (thumbnail) with the title
    cover_position: str = "center"
    cover_colour: str = "yellow"


@dataclass
class BatchResult:
    topic: str
    status: str = "pending"                # done | done_with_warnings | failed
    project_id: str | None = None
    title: str = ""
    video_path: str | None = None
    cover_path: str | None = None
    seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)
    error: str = ""


def parse_topics(text: str) -> list[str]:
    """One topic per line; blank lines, '#' comments and duplicates are skipped."""
    topics, seen = [], set()
    for line in (text or "").splitlines():
        topic = line.strip().lstrip("-•*").strip()
        if topic and not topic.startswith("#") and topic.lower() not in seen:
            seen.add(topic.lower())
            topics.append(topic)
    return topics


def estimate_runway_clips(n_topics: int, options: BatchOptions) -> int:
    """Clip generations a batch will request (keyframe image calls not counted)."""
    if options.use_mock_video or options.runway_mode == "animated":
        return 0
    return n_topics * options.num_scenes


def _apply_options(project: VideoProject, options: BatchOptions) -> None:
    project.voice_gender = options.voice_gender
    project.voice_speed = options.voice_speed
    if options.logo_path and Path(options.logo_path).exists():
        project.logo_path = options.logo_path
        project.logo_position = options.logo_position
        project.logo_size = options.logo_size
        project.logo_opacity = options.logo_opacity


def make_one(topic: str, options: BatchOptions, settings: Settings, store: ProjectStore,
             progress: Progress, script_fn: ScriptFn | None = None) -> BatchResult:
    result = BatchResult(topic=topic)
    try:
        progress("writing script", 0.05)
        if options.script_source == "demo":
            project = demo_project(topic, settings.aspect)
        else:
            req = ScriptRequest(topic=topic, tone=options.tone, audience=options.audience,
                                target_seconds=options.target_seconds, num_scenes=options.num_scenes)
            project = (script_fn or generate_script)(req, settings)
        _apply_options(project, options)
        store.save(project)
        result.project_id, result.title = project.project_id, project.title

        pipe = Pipeline(project, settings, store)
        progress("generating clips", 0.15)
        result.warnings += pipe.generate_all_clips(
            options.use_mock_video, options.runway_mode,
            progress=lambda msg, f: progress(msg, 0.15 + 0.5 * f))
        progress("voice-over", 0.7)
        pipe.generate_voice(options.tts_provider)
        pipe.generate_subtitles(max_chars=options.subtitle_max_chars)
        progress("rendering", 0.85)
        out = pipe.render(burn_subtitles=options.burn_subtitles)
        result.video_path, result.seconds = str(out), round(project.total_duration, 1)
        if options.make_cover:
            project.cover_position, project.cover_colour = options.cover_position, options.cover_colour
            try:
                result.cover_path = str(pipe.make_cover())
            except Exception as exc:  # the video is fine; only the cover is missing
                log.exception("Cover failed: %s", topic)
                result.warnings.append(f"Cover image: {exc}")
        result.status = "done_with_warnings" if result.warnings else "done"
    except Exception as exc:  # one topic must not stop the batch
        log.exception("Batch topic failed: %s", topic)
        result.status, result.error = "failed", str(exc)
    return result


def run_batch(topics: list[str], options: BatchOptions, settings: Settings, store: ProjectStore,
              progress: Progress = lambda msg, frac: None,
              script_fn: ScriptFn | None = None) -> tuple[list[BatchResult], Path]:
    """Run every topic; returns (results, batch folder with summary.csv)."""
    if not topics:
        raise ValueError("Add at least one topic.")
    if len(topics) > MAX_TOPICS:
        raise ValueError(f"Please use at most {MAX_TOPICS} topics per batch.")

    batch_dir = store.root.parent / "batches" / datetime.now().strftime("%Y%m%d-%H%M%S")
    batch_dir.mkdir(parents=True, exist_ok=True)
    results: list[BatchResult] = []
    n = len(topics)
    for i, topic in enumerate(topics):
        def sub(msg: str, frac: float, i=i, topic=topic) -> None:
            progress(f"Video {i + 1}/{n} · {topic[:40]} · {msg}", (i + frac) / n)

        results.append(make_one(topic, options, settings, store, sub, script_fn))
        write_summary(results, batch_dir / "summary.csv")
    progress("Batch finished", 1.0)
    return results, batch_dir


def write_summary(results: list[BatchResult], path: Path) -> Path:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["topic", "status", "title", "seconds", "project_id", "video", "cover", "notes"])
        for r in results:
            notes = r.error or "; ".join(r.warnings)
            writer.writerow([r.topic, r.status, r.title, r.seconds, r.project_id or "",
                             Path(r.video_path).name if r.video_path else "",
                             Path(r.cover_path).name if r.cover_path else "", notes])
    return path


def safe_filename(text: str, limit: int = 40) -> str:
    """Keep letters, digits and Malayalam vowel signs; spaces become underscores."""
    kept = "".join(c for c in text if c.isalnum() or c in " _-"
                   or unicodedata.category(c).startswith("M") or c in "\u200c\u200d")
    return (kept.strip()[:limit].replace(" ", "_")) or "video"


def zip_videos(results: list[BatchResult], batch_dir: Path) -> Path:
    """ZIP of every finished video (01_<title>.mp4 ...), its cover (01_<title>.jpg) and summary.csv."""
    target = batch_dir / "videos.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as zf:
        for i, r in enumerate(results, start=1):
            name = f"{i:02d}_{safe_filename(r.title or r.topic)}"
            if r.video_path and Path(r.video_path).exists():
                zf.write(r.video_path, f"{name}.mp4")
            if r.cover_path and Path(r.cover_path).exists():
                zf.write(r.cover_path, f"{name}.jpg")
        summary = batch_dir / "summary.csv"
        if summary.exists():
            zf.write(summary, "summary.csv")
    return target
