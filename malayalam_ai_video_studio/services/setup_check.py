"""One-click setup check: is every service reachable and every key accepted?

Each check is cheap and free: no text, images or videos are generated.
Results never include key values.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import requests

from config import Settings
from utils.ffmpeg_utils import ffmpeg_available

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"


@dataclass
class CheckResult:
    name: str
    status: str          # ok | warn | fail | skip
    detail: str
    fix: str = ""


def check_ffmpeg() -> CheckResult:
    if not ffmpeg_available():
        return CheckResult("FFmpeg", FAIL, "ffmpeg/ffprobe not found.",
                           "Install FFmpeg (see README) and restart the terminal.")
    filters = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    version = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.split("\n")[0]
    if " ass " not in filters:
        return CheckResult("FFmpeg", WARN, f"{version} — but without libass, so subtitles can't be burned in.",
                           "Install a full FFmpeg build (the standard apt/brew/winget packages include libass).")
    return CheckResult("FFmpeg", OK, version.replace("Copyright", "").split(" (c)")[0].strip())


def check_font(settings: Settings) -> CheckResult:
    fonts_dir = settings.fonts_dir
    if fonts_dir.is_dir() and any(p.suffix.lower() in {".ttf", ".otf"} for p in fonts_dir.iterdir()):
        return CheckResult("Malayalam font", OK, f"Font files found in {fonts_dir.name}/.")
    if shutil.which("fc-list"):
        found = subprocess.run(["fc-list", f":family={settings.subtitle_font}"],
                               capture_output=True, text=True).stdout.strip()
        if found:
            return CheckResult("Malayalam font", OK, f"{settings.subtitle_font} is installed.")
        return CheckResult("Malayalam font", FAIL, f"{settings.subtitle_font} is not installed.",
                           "Install it (see assets/fonts/README.md), or subtitles show empty boxes.")
    return CheckResult("Malayalam font", WARN, "Couldn't check installed fonts on this computer.",
                       f"Make sure {settings.subtitle_font} is installed, or put its .ttf files in assets/fonts/.")


def check_claude(settings: Settings, client=None) -> CheckResult:
    if not settings.anthropic_api_key and client is None:
        return CheckResult("Claude (script)", SKIP, "ANTHROPIC_API_KEY is not set.",
                           "Add it to .streamlit/secrets.toml to generate scripts.")
    import anthropic

    try:
        client = client or anthropic.Anthropic(api_key=settings.anthropic_api_key)
        info = client.models.retrieve(settings.claude_model)  # metadata only, no tokens used
        return CheckResult("Claude (script)", OK, f"Key accepted · model {info.id} is available.")
    except anthropic.AuthenticationError:
        return CheckResult("Claude (script)", FAIL, "The API key was rejected.",
                           "Copy the key again from the Claude Console; check for extra spaces or quotes.")
    except anthropic.NotFoundError:
        return CheckResult("Claude (script)", FAIL, f"Model {settings.claude_model} isn't available to this key.",
                           "Set CLAUDE_MODEL to a model your account can use.")
    except anthropic.APIConnectionError:
        return CheckResult("Claude (script)", FAIL, "Couldn't reach the Claude API.",
                           "Check your internet connection, VPN or firewall.")
    except anthropic.APIStatusError as exc:
        return CheckResult("Claude (script)", FAIL, f"Claude API error {exc.status_code}.", "Try again shortly.")


def check_runway(settings: Settings, session: requests.Session | None = None) -> CheckResult:
    key = settings.runway_api_key
    if not key:
        return CheckResult("Runway (video)", SKIP, "RUNWAYML_API_SECRET is not set — mock mode only.",
                           "Add it to .streamlit/secrets.toml to make real AI clips.")
    http = session or requests
    try:
        resp = http.get(f"{settings.runway_base_url.rstrip('/')}/v1/organization", timeout=20,
                        headers={"Authorization": f"Bearer {key}",
                                 "X-Runway-Version": settings.runway_api_version})
    except requests.RequestException:
        return CheckResult("Runway (video)", FAIL, f"Couldn't reach {settings.runway_base_url}.",
                           "Check your internet connection, VPN or firewall.")
    if resp.status_code == 401:
        return CheckResult("Runway (video)", FAIL, "The API key was rejected (401).",
                           "Create a new key in the Runway developer portal and paste it again.")
    if resp.status_code == 400 and "version" in resp.text.lower():
        return CheckResult("Runway (video)", FAIL, f"Runway didn't accept API version {settings.runway_api_version}.",
                           "Set RUNWAY_API_VERSION to the version shown in Runway's API docs.")
    if resp.status_code == 404:
        return CheckResult("Runway (video)", WARN, "Key not checked: Runway's account endpoint wasn't found.",
                           "Generate one clip with mock mode off to test the key.")
    if resp.status_code >= 400:
        return CheckResult("Runway (video)", FAIL, f"Runway answered {resp.status_code}: {resp.text[:150]}",
                           "Paste this message to Claude Code for help.")
    try:
        credits = resp.json().get("creditBalance")
    except ValueError:
        credits = None
    detail = "Key accepted" + (f" · {credits} credits left" if credits is not None else "")
    status = WARN if credits == 0 else OK
    return CheckResult("Runway (video)", status, detail,
                       "Add credits in the Runway developer portal." if credits == 0 else
                       f"Models in use: {settings.runway_video_model} / {settings.runway_image_model}. "
                       "Generate one clip to confirm they're still offered.")


def check_gtts(settings: Settings) -> CheckResult:
    try:
        from gtts import gTTS
        from gtts.tts import gTTSError
    except ImportError:
        return CheckResult("gTTS (free voice)", FAIL, "gTTS is not installed.", "Run: pip install -r requirements.txt")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            gTTS("നമസ്കാരം", lang="ml", tld=settings.gtts_tld).save(str(Path(tmp) / "t.mp3"))
        except gTTSError:
            return CheckResult("gTTS (free voice)", FAIL, "Couldn't reach Google's speech service.",
                               "Check your internet connection, or use Azure / Google Cloud voices.")
    return CheckResult("gTTS (free voice)", OK, "Malayalam speech works.")


def check_piper(settings: Settings) -> CheckResult:
    from services.tts_engine import PiperTTSProvider

    missing = [v for v in (settings.piper_voice_female, settings.piper_voice_male)
               if not PiperTTSProvider.find_voice(settings.piper_models_dir, v)]
    if len(missing) == 2:
        return CheckResult("Piper (clear offline voice)", SKIP, "Voices not downloaded.",
                           "Run once: python download_voices.py (Meera + Arjun, ~290 MB).")
    try:
        import sherpa_onnx
    except ImportError:
        return CheckResult("Piper (clear offline voice)", FAIL, "sherpa-onnx is not installed.",
                           'pip install "sherpa-onnx>=1.12,<2"')
    if int(sherpa_onnx.__version__.split(".")[0]) >= 2:
        return CheckResult("Piper (clear offline voice)", FAIL,
                           f"sherpa-onnx {sherpa_onnx.__version__} can't read Malayalam text.",
                           'pip install "sherpa-onnx>=1.12,<2"')
    detail = "Meera (female) and Arjun (male) ready." if not missing else f"Missing: {', '.join(missing)}"
    return CheckResult("Piper (clear offline voice)", WARN if missing else OK, detail,
                       "Run: python download_voices.py" if missing else "")


def check_optional_voices(settings: Settings) -> list[CheckResult]:
    results = []
    if settings.azure_speech_key:
        results.append(CheckResult("Azure voices", OK, "AZURE_SPEECH_KEY is set (checked when you generate).",
                                   "pip install azure-cognitiveservices-speech if you haven't."))
    if settings.google_credentials_path:
        exists = Path(settings.google_credentials_path).exists()
        results.append(CheckResult("Google Cloud voices", OK if exists else FAIL,
                                   "Service-account file found." if exists else "The credentials file doesn't exist.",
                                   "" if exists else "Fix the GOOGLE_APPLICATION_CREDENTIALS path."))
    return results


ICONS = {OK: "✅", WARN: "⚠️", FAIL: "❌", SKIP: "➖"}


def as_text(results: list[CheckResult]) -> str:
    """Plain-text report that is safe to paste (contains no key values)."""
    return "\n".join(f"{ICONS[r.status]} {r.name}: {r.detail}" + (f" → {r.fix}" if r.fix else "")
                     for r in results)


def run_all(settings: Settings) -> list[CheckResult]:
    return [check_ffmpeg(), check_font(settings), check_claude(settings), check_runway(settings),
            check_gtts(settings), check_piper(settings), *check_optional_voices(settings)]
