"""Application settings.

Secrets are read ONLY from environment variables or Streamlit's
``st.secrets`` (``.streamlit/secrets.toml``). Nothing secret is hard-coded,
logged or written to project files.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent

# Aspect ratio presets: output resolution + matching Runway "ratio" strings.
ASPECT_PRESETS: dict[str, dict] = {
    "9:16": {"width": 1080, "height": 1920, "runway_video_ratio": "720:1280",
             "runway_image_ratio": "1080:1920", "label": "9:16 — Reels / Shorts"},
    "16:9": {"width": 1920, "height": 1080, "runway_video_ratio": "1280:720",
             "runway_image_ratio": "1920:1080", "label": "16:9 — YouTube"},
    "1:1": {"width": 1080, "height": 1080, "runway_video_ratio": "960:960",
            "runway_image_ratio": "1024:1024", "label": "1:1 — Square"},
}
DEFAULT_ASPECT = "9:16"

TTS_PROVIDERS = ("gtts", "piper", "google_cloud", "azure", "silent")
DEFAULT_TTS_PROVIDER = "gtts"

VOICE_GENDERS = ("female", "male")
DEFAULT_VOICE_GENDER = "female"


def get_secret(name: str, default: str | None = None) -> str | None:
    """Return a secret from the environment, then ``st.secrets``.

    Never print or log the returned value.
    """
    value = os.environ.get(name)
    if value:
        return value
    try:  # Streamlit may not be installed / running (e.g. in tests).
        import streamlit as st

        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:  # noqa: BLE001 - missing secrets.toml raises various errors
        pass
    return default


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    # --- Claude (script generation) ---
    claude_model: str = field(default_factory=lambda: _env("CLAUDE_MODEL", "claude-opus-5-5"))
    claude_effort: str = field(default_factory=lambda: _env("CLAUDE_EFFORT", "medium"))

    # --- Runway ---
    # Model names / API version change over time: confirm them against the
    # Runway developer docs and override via environment variables.
    runway_base_url: str = field(default_factory=lambda: _env("RUNWAY_BASE_URL", "https://api.dev.runwayml.com"))
    runway_api_version: str = field(default_factory=lambda: _env("RUNWAY_API_VERSION", "2024-11-06"))
    runway_video_model: str = field(default_factory=lambda: _env("RUNWAY_VIDEO_MODEL", "gen4_turbo"))
    runway_image_model: str = field(default_factory=lambda: _env("RUNWAY_IMAGE_MODEL", "gen4_image"))
    runway_text_to_video_model: str = field(default_factory=lambda: _env("RUNWAY_TEXT_TO_VIDEO_MODEL", "gen4.5"))
    runway_poll_interval: float = field(default_factory=lambda: float(_env("RUNWAY_POLL_INTERVAL", "5")))
    runway_timeout: float = field(default_factory=lambda: float(_env("RUNWAY_TIMEOUT", "600")))

    # --- Voice-over ---
    tts_provider: str = field(default_factory=lambda: _env("TTS_PROVIDER", DEFAULT_TTS_PROVIDER))
    gtts_tld: str = field(default_factory=lambda: _env("GTTS_TLD", "co.in"))
    voice_gender: str = field(default_factory=lambda: _env("VOICE_GENDER", DEFAULT_VOICE_GENDER))
    voice_speed: float = field(default_factory=lambda: float(_env("VOICE_SPEED", "1.0")))  # 1.0 = normal
    # Voice names per gender; override if your account offers others.
    google_voice_female: str = field(default_factory=lambda: _env("GOOGLE_TTS_VOICE_FEMALE", "ml-IN-Wavenet-A"))
    google_voice_male: str = field(default_factory=lambda: _env("GOOGLE_TTS_VOICE_MALE", "ml-IN-Wavenet-B"))
    azure_voice_female: str = field(default_factory=lambda: _env("AZURE_TTS_VOICE_FEMALE", "ml-IN-SobhanaNeural"))
    azure_voice_male: str = field(default_factory=lambda: _env("AZURE_TTS_VOICE_MALE", "ml-IN-MidhunNeural"))
    # gTTS has one (female) Malayalam voice; "male" lowers its pitch by this factor.
    piper_models_dir: Path = field(default_factory=lambda: Path(_env("PIPER_MODELS_DIR",
                                                                     str(APP_DIR / "assets" / "voices"))))
    piper_voice_female: str = field(default_factory=lambda: _env("PIPER_VOICE_FEMALE", "vits-piper-ml_IN-meera-medium"))
    piper_voice_male: str = field(default_factory=lambda: _env("PIPER_VOICE_MALE", "vits-piper-ml_IN-arjun-medium"))
    gtts_male_pitch: float = field(default_factory=lambda: float(_env("GTTS_MALE_PITCH", "0.80")))
    azure_speech_region: str = field(default_factory=lambda: _env("AZURE_SPEECH_REGION", "centralindia"))

    # --- Video ---
    aspect: str = field(default_factory=lambda: _env("VIDEO_ASPECT", DEFAULT_ASPECT))
    fps: int = field(default_factory=lambda: int(_env("VIDEO_FPS", "30")))
    scene_padding: float = 0.35  # seconds of silence after each narration
    subtitle_font: str = field(default_factory=lambda: _env("SUBTITLE_FONT", "Noto Sans Malayalam"))
    fonts_dir: Path = field(default_factory=lambda: Path(_env("FONTS_DIR", str(APP_DIR / "assets" / "fonts"))))

    # --- Storage ---
    output_dir: Path = field(default_factory=lambda: Path(_env("OUTPUT_DIR", str(APP_DIR / "output"))))

    @property
    def aspect_preset(self) -> dict:
        return ASPECT_PRESETS.get(self.aspect, ASPECT_PRESETS[DEFAULT_ASPECT])

    def piper_voice(self, gender: str) -> str:
        return self.piper_voice_male if gender == "male" else self.piper_voice_female

    def google_voice(self, gender: str) -> str:
        return self.google_voice_male if gender == "male" else self.google_voice_female

    def azure_voice(self, gender: str) -> str:
        return self.azure_voice_male if gender == "male" else self.azure_voice_female

    @property
    def width(self) -> int:
        return self.aspect_preset["width"]

    @property
    def height(self) -> int:
        return self.aspect_preset["height"]

    # Secrets are exposed as properties so they are never stored in __repr__.
    @property
    def anthropic_api_key(self) -> str | None:
        return get_secret("ANTHROPIC_API_KEY")

    @property
    def runway_api_key(self) -> str | None:
        return get_secret("RUNWAYML_API_SECRET")

    @property
    def azure_speech_key(self) -> str | None:
        return get_secret("AZURE_SPEECH_KEY")

    @property
    def google_credentials_path(self) -> str | None:
        return get_secret("GOOGLE_APPLICATION_CREDENTIALS")

    def secret_status(self) -> dict[str, bool]:
        """Which secrets are configured (booleans only, never values)."""
        return {
            "ANTHROPIC_API_KEY": bool(self.anthropic_api_key),
            "RUNWAYML_API_SECRET": bool(self.runway_api_key),
            "AZURE_SPEECH_KEY": bool(self.azure_speech_key),
            "GOOGLE_APPLICATION_CREDENTIALS": bool(self.google_credentials_path),
        }
