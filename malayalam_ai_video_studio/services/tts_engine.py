"""Malayalam voice-over providers behind one small interface.

* ``gtts``          – Google Translate TTS via gTTS (free, no key, needs internet)
* ``google_cloud``  – Google Cloud Text-to-Speech (``ml-IN`` voices, optional dependency)
* ``azure``         – Azure Speech (``ml-IN-SobhanaNeural`` / ``ml-IN-MidhunNeural``, optional dependency)
* ``silent``        – offline placeholder: silence of the estimated speech length
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from pathlib import Path

from config import Settings
from utils.ffmpeg_utils import run_ffmpeg
from utils.malayalam_text import estimate_speech_seconds, normalize

log = logging.getLogger(__name__)


class TTSError(RuntimeError):
    pass


class TTSProvider(ABC):
    name = "base"
    extension = ".mp3"

    @abstractmethod
    def synthesize(self, text: str, out_path: Path) -> Path:
        """Write speech for ``text`` to ``out_path`` and return the path."""


class GTTSProvider(TTSProvider):
    name = "gtts"

    def __init__(self, tld: str = "co.in", slow: bool = False):
        self.tld, self.slow = tld, slow

    def synthesize(self, text: str, out_path: Path) -> Path:
        try:
            from gtts import gTTS
            from gtts.tts import gTTSError
        except ImportError as exc:
            raise TTSError("gTTS is not installed: pip install gTTS") from exc
        try:
            gTTS(text=normalize(text), lang="ml", tld=self.tld, slow=self.slow).save(str(out_path))
        except gTTSError as exc:
            raise TTSError(f"gTTS failed (internet access to Google is required): {exc}") from exc
        return out_path


class GoogleCloudTTSProvider(TTSProvider):
    name = "google_cloud"

    def __init__(self, voice: str = "ml-IN-Wavenet-A", speaking_rate: float = 1.0):
        self.voice, self.speaking_rate = voice, speaking_rate

    def synthesize(self, text: str, out_path: Path) -> Path:
        try:
            from google.cloud import texttospeech
        except ImportError as exc:
            raise TTSError("Install google-cloud-texttospeech to use Google Cloud TTS.") from exc
        client = texttospeech.TextToSpeechClient()  # uses GOOGLE_APPLICATION_CREDENTIALS
        response = client.synthesize_speech(
            input=texttospeech.SynthesisInput(text=normalize(text)),
            voice=texttospeech.VoiceSelectionParams(language_code="ml-IN", name=self.voice),
            audio_config=texttospeech.AudioConfig(
                audio_encoding=texttospeech.AudioEncoding.MP3, speaking_rate=self.speaking_rate),
        )
        out_path.write_bytes(response.audio_content)
        return out_path


class AzureTTSProvider(TTSProvider):
    name = "azure"
    extension = ".wav"

    def __init__(self, key: str | None, region: str, voice: str = "ml-IN-SobhanaNeural"):
        if not key:
            raise TTSError("AZURE_SPEECH_KEY is not set.")
        self.key, self.region, self.voice = key, region, voice

    def synthesize(self, text: str, out_path: Path) -> Path:
        try:
            import azure.cognitiveservices.speech as speechsdk
        except ImportError as exc:
            raise TTSError("Install azure-cognitiveservices-speech to use Azure TTS.") from exc
        config = speechsdk.SpeechConfig(subscription=self.key, region=self.region)
        config.speech_synthesis_voice_name = self.voice
        audio = speechsdk.audio.AudioOutputConfig(filename=str(out_path))
        result = speechsdk.SpeechSynthesizer(speech_config=config, audio_config=audio).speak_text_async(
            normalize(text)).get()
        if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
            raise TTSError(f"Azure TTS failed: {result.reason}")
        return out_path


class SilentTTSProvider(TTSProvider):
    """Offline placeholder so subtitles/editing can be tested without TTS."""

    name = "silent"
    extension = ".wav"

    def synthesize(self, text: str, out_path: Path) -> Path:
        seconds = estimate_speech_seconds(text)
        run_ffmpeg(["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", f"{seconds:.2f}", str(out_path)])
        return out_path


def get_tts_provider(name: str, settings: Settings) -> TTSProvider:
    if name == "gtts":
        return GTTSProvider(tld=settings.gtts_tld)
    if name == "google_cloud":
        return GoogleCloudTTSProvider(voice=settings.google_tts_voice)
    if name == "azure":
        return AzureTTSProvider(settings.azure_speech_key, settings.azure_speech_region, settings.azure_tts_voice)
    if name == "silent":
        return SilentTTSProvider()
    raise TTSError(f"Unknown TTS provider: {name}")
