"""Runs the steps on a VideoProject: clips -> voice -> subtitles -> render.

Every step saves the project so work survives page reloads, and each step
can be re-run on its own (e.g. regenerate one scene's clip).
"""

from __future__ import annotations

import dataclasses
import logging
from pathlib import Path
from typing import Callable

from config import Settings
from core.models import VideoProject
from core.project_store import ProjectStore
from services import animated_visuals, subtitle_generator, video_editor
from services.runway_client import MockRunwayClient, RunwayClient
from services.tts_engine import TTSProvider, get_tts_provider
from utils.ffmpeg_utils import probe_duration

log = logging.getLogger(__name__)
Progress = Callable[[str, float], None]


def _noop(msg: str, frac: float) -> None:
    pass


def voice_signature(engine: str, gender: str, speed: float) -> str:
    """Identifies the voice settings an existing voice-over was made with."""
    return f"{engine}:{gender}:{float(speed):.2f}"


def parse_voice_signature(signature: str) -> tuple[str, str, float]:
    """Inverse of voice_signature; older projects stored only "<engine>:<gender>"."""
    parts = signature.split(":")
    engine = parts[0]
    gender = parts[1] if len(parts) > 1 else "female"
    speed = float(parts[2]) if len(parts) > 2 else 1.0
    return engine, gender, speed


class Pipeline:
    def __init__(self, project: VideoProject, settings: Settings, store: ProjectStore):
        self.project = project
        # The project's own aspect ratio wins over the global default.
        self.settings = dataclasses.replace(settings, aspect=project.aspect)
        self.store = store

    def save(self) -> None:
        self.store.save(self.project)

    def scene_seconds(self, scene) -> float:
        return scene.scene_duration + self.settings.scene_padding

    # ---------- visuals ----------
    def make_video_client(self, use_mock: bool):
        if use_mock:
            return MockRunwayClient(self.settings)
        return RunwayClient(self.settings.runway_api_key or "", self.settings)

    def generate_clip(self, index: int, use_mock: bool, mode: str = "image_to_video",
                      on_status: Callable[[str, float | None], None] | None = None) -> Path:
        scene = self.project.scenes[index]
        out = self.store.path(self.project, "clips", f"scene_{scene.uid}.mp4")
        if mode == animated_visuals.ANIMATED_MODE:
            return self.make_animated_clip(index, on_status)
        client = self.make_video_client(use_mock)
        kwargs = dict(prompt=scene.visual_prompt, out_path=out, duration=scene.scene_duration,
                      reference_image=scene.reference_image, mode=mode,
                      keyframe_path=self.store.path(self.project, "images", f"scene_{scene.uid}.png"),
                      on_progress=on_status)
        if use_mock:
            kwargs["index"] = index
        path, task_id = client.generate_clip(**kwargs)
        scene.clip_path, scene.runway_task_id = str(path), task_id
        self.save()
        return path

    def make_animated_clip(self, index: int,
                           on_status: Callable[[str, float | None], None] | None = None) -> Path:
        """Free motion-graphics clip for one scene (no Runway), as long as the scene."""
        scene = self.project.scenes[index]
        if on_status:
            on_status("animating", None)
        text = scene.on_screen_text.strip() or animated_visuals.headline_for(scene.narration)
        out = self.store.path(self.project, "clips", f"scene_{scene.uid}.mp4")
        animated_visuals.make_animated_clip(
            text, out, self.scene_seconds(scene), self.settings.width, self.settings.height,
            self.settings.fps, index=index, font=self.settings.subtitle_font, fonts_dir=self.settings.fonts_dir)
        scene.clip_path, scene.runway_task_id = str(out), animated_visuals.TASK_ID
        self.save()
        return out

    def generate_all_clips(self, use_mock: bool, mode: str = "image_to_video",
                           progress: Progress = _noop, only_missing: bool = True) -> list[str]:
        errors = []
        n = len(self.project.scenes)
        for i, scene in enumerate(self.project.scenes):
            if only_missing and scene.clip_path and Path(scene.clip_path).exists():
                continue
            progress(f"Scene {i + 1}/{n}: generating clip", i / n)
            try:
                self.generate_clip(i, use_mock, mode,
                                   on_status=lambda st, p, i=i: progress(f"Scene {i + 1}/{n}: {st}", i / n))
            except Exception as exc:  # keep going; report per scene
                log.exception("Clip generation failed for scene %d", i)
                errors.append(f"Scene {i + 1}: {exc}")
        progress("Clips done", 1.0)
        return errors

    # ---------- voice ----------
    def generate_voice(self, provider_name: str | None = None, progress: Progress = _noop,
                       provider: TTSProvider | None = None, gender: str | None = None,
                       speed: float | None = None) -> None:
        if gender:
            self.project.voice_gender = gender
        if speed is not None:
            self.project.voice_speed = float(speed)
        tts = provider or get_tts_provider(provider_name or self.settings.tts_provider, self.settings,
                                           self.project.voice_gender, self.project.voice_speed)
        n = len(self.project.scenes)
        for i, scene in enumerate(self.project.scenes):
            progress(f"Voice-over {i + 1}/{n}", i / n)
            out = self.store.path(self.project, "audio", f"scene_{scene.uid}{tts.extension}")
            tts.synthesize(scene.narration, out)
            scene.audio_path = str(out)
            scene.audio_duration = round(probe_duration(out), 3)
        self.project.voice_used = voice_signature(tts.name, self.project.voice_gender, self.project.voice_speed)
        self.save()
        progress("Voice-over done", 1.0)

    def preview_voice(self, provider_name: str, gender: str, text: str | None = None,
                      speed: float = 1.0) -> Path:
        """Short sample of the chosen voice (not used in the video)."""
        tts = get_tts_provider(provider_name, self.settings, gender, speed)
        out = self.store.path(self.project, "audio",
                              f"preview_{provider_name}_{gender}_{speed:.2f}{tts.extension}")
        sample = text or (self.project.scenes[0].narration if self.project.scenes else "നമസ്കാരം, കേരളം.")
        return tts.synthesize(sample, out)

    # ---------- subtitles ----------
    def generate_subtitles(self, max_chars: int = 28, max_lines: int = 2) -> tuple[Path, Path]:
        cues = subtitle_generator.build_cues(self.project.scenes, padding=self.settings.scene_padding,
                                             max_chars=max_chars, max_lines=max_lines)
        srt, ass = subtitle_generator.write_subtitles(
            cues,
            self.store.path(self.project, "subtitles", "subtitles.srt"),
            self.store.path(self.project, "subtitles", "subtitles.ass"),
            self.settings.width, self.settings.height, self.settings.subtitle_font,
        )
        self.project.srt_path, self.project.ass_path = str(srt), str(ass)
        self.save()
        return srt, ass

    # ---------- logo / watermark ----------
    def logo_options(self) -> video_editor.LogoOptions | None:
        p = self.project
        if not (p.logo_path and Path(p.logo_path).exists()):
            return None
        return video_editor.LogoOptions(Path(p.logo_path), p.logo_position, p.logo_size, p.logo_opacity)

    def preview_logo(self) -> Path:
        logo = self.logo_options()
        if logo is None:
            raise ValueError("Upload a logo first.")
        first = next((Path(s.clip_path) for s in self.project.scenes
                      if s.clip_path and Path(s.clip_path).exists()), None)
        out = self.store.path(self.project, "render", "logo_preview.jpg")
        return video_editor.preview_logo(first, logo, out, self.settings.width, self.settings.height)

    # ---------- cover image ----------
    def make_cover(self, include_logo: bool = True) -> Path:
        """Cover image from the project's cover settings; saved as render/cover.jpg."""
        p = self.project
        if not p.scenes:
            raise ValueError("The project has no scenes.")
        p.cover_scene = min(max(int(p.cover_scene), 0), len(p.scenes) - 1)
        scene = p.scenes[p.cover_scene]
        clip = Path(scene.clip_path) if scene.clip_path and Path(scene.clip_path).exists() else None
        # Stay inside the raw clip: it can be shorter than the scene it is looped over.
        at = min(max(float(p.cover_time), 0.0), max(probe_duration(clip) - 0.1, 0.0)) if clip else 0.0
        ass = self.store.path(p, "subtitles", "cover.ass")
        ass.write_text(subtitle_generator.cover_ass(
            p.cover_title if p.cover_title is not None else p.title,
            self.settings.width, self.settings.height, self.settings.subtitle_font,
            p.cover_position, p.cover_colour), encoding="utf-8")
        out = self.store.path(p, "render", "cover.jpg")
        video_editor.make_cover(clip, at, ass, out, self.settings.width, self.settings.height,
                                self.settings.fonts_dir, self.logo_options() if include_logo else None)
        p.cover_path = str(out)
        self.save()
        return out

    # ---------- render ----------
    def render(self, burn_subtitles: bool = True, progress: Progress = _noop) -> Path:
        # Animated clips are cheap: remake them so they match the final timing and on-screen text.
        for i, s in enumerate(self.project.scenes):
            if s.runway_task_id == animated_visuals.TASK_ID:
                progress(f"Animating scene {i + 1}", 0.0)
                self.make_animated_clip(i)
        media = [
            (Path(s.clip_path) if s.clip_path else None,
             Path(s.audio_path) if s.audio_path else None,
             self.scene_seconds(s))
            for s in self.project.scenes
        ]
        if burn_subtitles and not (self.project.ass_path and Path(self.project.ass_path).exists()):
            self.generate_subtitles()
        out = self.store.path(self.project, "render", "final.mp4")
        music = self.project.background_music_path
        video_editor.render_video(
            media, self.store.project_dir(self.project) / "render" / "work", out,
            self.settings.width, self.settings.height, self.settings.fps,
            ass_path=Path(self.project.ass_path) if burn_subtitles else None,
            fonts_dir=self.settings.fonts_dir,
            music=Path(music) if music and Path(music).exists() else None,
            music_volume=self.project.music_volume,
            logo=self.logo_options(),
            progress=progress,
        )
        self.project.final_video_path = str(out)
        self.save()
        return out
