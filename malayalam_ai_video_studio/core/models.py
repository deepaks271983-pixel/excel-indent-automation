"""Plain data models shared by every pipeline step (JSON-serialisable)."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone


def _from_dict(cls, data: dict):
    allowed = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in allowed})


@dataclass
class Scene:
    index: int
    narration: str                      # Malayalam voice-over text
    visual_prompt: str                  # English prompt for Runway
    duration_hint: float = 5.0          # seconds suggested by the script
    reference_image: str | None = None  # local path of an optional uploaded image
    clip_path: str | None = None        # raw generated clip
    audio_path: str | None = None       # voice-over for this scene
    audio_duration: float | None = None
    runway_task_id: str | None = None
    on_screen_text: str = ""            # headline for animated visuals ("" = first words of the narration)
    uid: str = field(default_factory=lambda: uuid.uuid4().hex[:8])  # stable id for UI widgets

    @property
    def scene_duration(self) -> float:
        """Final on-screen length: narration length if known, else the hint."""
        return float(self.audio_duration or self.duration_hint)

    @classmethod
    def from_dict(cls, data: dict) -> "Scene":
        return _from_dict(cls, data)


@dataclass
class SubtitleCue:
    start: float
    end: float
    text: str


@dataclass
class ScriptRequest:
    topic: str
    tone: str = "informative"
    audience: str = "general Malayali audience"
    platform: str = "Instagram Reels / YouTube Shorts"
    target_seconds: int = 45
    num_scenes: int = 6
    extra_instructions: str = ""


@dataclass
class VideoProject:
    title: str
    topic: str = ""
    aspect: str = "9:16"
    description: str = ""
    hashtags: list[str] = field(default_factory=list)
    scenes: list[Scene] = field(default_factory=list)
    project_id: str = field(default_factory=lambda: datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6])
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    narration_path: str | None = None
    srt_path: str | None = None
    ass_path: str | None = None
    final_video_path: str | None = None
    background_music_path: str | None = None
    music_volume: float = 0.15
    voice_gender: str = "female"
    logo_path: str | None = None
    logo_position: str = "top-right"
    logo_size: float = 0.15        # fraction of video width
    logo_opacity: float = 0.85
    voice_speed: float = 1.0       # 1.0 = normal, 0.75 = slower, 1.25 = faster
    voice_used: str | None = None  # "<engine>:<gender>:<speed>" of the current voice-over
    cover_path: str | None = None  # cover image / thumbnail (JPG)
    cover_title: str | None = None # None = use the project title
    cover_scene: int = 0           # scene the cover frame is taken from
    cover_time: float = 1.0        # seconds into that scene's clip
    cover_position: str = "center"
    cover_colour: str = "yellow"

    @property
    def total_duration(self) -> float:
        return sum(s.scene_duration for s in self.scenes)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "VideoProject":
        data = dict(data)
        scenes = [Scene.from_dict(s) for s in data.pop("scenes", [])]
        project = _from_dict(cls, data)
        project.scenes = scenes
        return project
