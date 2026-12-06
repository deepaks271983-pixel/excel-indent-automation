"""Malayalam voice-over providers behind one small interface.

* ``gtts``          – Google Translate TTS via gTTS (free, no key, needs internet).
                      Has ONE Malayalam voice (female); "male" lowers its pitch with FFmpeg.
* ``piper``         – Piper neural voices, offline and free: female "Meera", male "Arjun"
                      (run ``python download_voices.py`` once; needs ``sherpa-onnx<2``)
* ``google_cloud``  – Google Cloud Text-to-Speech: female ``ml-IN-Wavenet-A``, male ``ml-IN-Wavenet-B``
* ``azure``         – Azure Speech: female ``ml-IN-SobhanaNeural``, male ``ml-IN-MidhunNeural``
* ``silent``        – offline placeholder: silence of the estimated speech length

Every provider takes a voice gender (``"female"`` / ``"male"``) and a speaking
speed (1.0 = normal; MIN_SPEED-MAX_SPEED). Azure, Google and Piper change speed natively;
gTTS speed is changed afterwards with FFmpeg ``atempo``, which keeps the pitch.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from config import Settings
from utils.ffmpeg_utils import run_ffmpeg
from utils.malayalam_text import estimate_speech_seconds, normalize

log = logging.getLogger(__name__)

MIN_SPEED, MAX_SPEED = 0.5, 2.0


def check_speed(speed: float) -> float:
    speed = float(speed)
    if not MIN_SPEED <= speed <= MAX_SPEED:
        raise TTSError(f"Speaking speed must be between {MIN_SPEED} and {MAX_SPEED} (got {speed}).")
    return speed


class TTSError(RuntimeError):
    pass


class TTSProvider(ABC):
    name = "base"
    extension = ".mp3"

    @abstractmethod
    def synthesize(self, text: str, out_path: Path) -> Path:
        """Write speech for ``text`` to ``out_path`` and return the path."""


def adjust_voice(src: Path, dst: Path, pitch: float = 1.0, speed: float = 1.0) -> Path:
    """Change pitch and/or speed in one FFmpeg pass.

    ``pitch`` < 1 deepens the voice; ``speed`` > 1 talks faster. Resampling
    with ``asetrate`` changes pitch *and* speed together, so ``atempo`` then
    sets the speed to exactly ``speed`` without touching the pitch.
    """
    if not 0.5 <= pitch <= 1.0:
        raise TTSError("Pitch factor must be between 0.5 and 1.0.")
    speed = check_speed(speed)
    filters = []
    if pitch != 1.0:
        rate = 24000  # resample first so asetrate works from a known rate
        filters += [f"aresample={rate}", f"asetrate={rate * pitch:.0f}", "aresample=44100"]
    tempo = speed / pitch
    if abs(tempo - 1.0) > 1e-3:
        filters.append(f"atempo={tempo:.4f}")
    if filters:
        run_ffmpeg(["-i", str(src), "-af", ",".join(filters), "-ac", "1", "-b:a", "128k", str(dst)])
    else:
        run_ffmpeg(["-i", str(src), "-c", "copy", str(dst)])
    return dst


def lower_pitch(src: Path, dst: Path, factor: float = 0.80) -> Path:
    """Lower the pitch by ``factor`` (<1) while keeping the original speed."""
    if not 0.5 <= factor < 1.0:
        raise TTSError("Pitch factor must be between 0.5 and 1.0.")
    return adjust_voice(src, dst, pitch=factor)


class GTTSProvider(TTSProvider):
    name = "gtts"

    def __init__(self, tld: str = "co.in", slow: bool = False, gender: str = "female",
                 male_pitch: float = 0.80, speed: float = 1.0):
        self.tld, self.slow, self.gender, self.male_pitch = tld, slow, gender, male_pitch
        self.speed = check_speed(speed)

    def _save(self, text: str, out_path: Path) -> Path:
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

    def synthesize(self, text: str, out_path: Path) -> Path:
        pitch = self.male_pitch if self.gender == "male" else 1.0
        if pitch == 1.0 and self.speed == 1.0:
            return self._save(text, out_path)
        raw = out_path.with_name(out_path.stem + "_raw.mp3")
        try:
            self._save(text, raw)
            return adjust_voice(raw, out_path, pitch=pitch, speed=self.speed)
        finally:
            raw.unlink(missing_ok=True)


class GoogleCloudTTSProvider(TTSProvider):
    name = "google_cloud"

    def __init__(self, voice: str = "ml-IN-Wavenet-A", speaking_rate: float = 1.0):
        self.voice, self.speaking_rate = voice, check_speed(speaking_rate)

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

    def __init__(self, key: str | None, region: str, voice: str = "ml-IN-SobhanaNeural",
                 speed: float = 1.0):
        if not key:
            raise TTSError("AZURE_SPEECH_KEY is not set.")
        self.key, self.region, self.voice = key, region, voice
        self.speed = check_speed(speed)

    def ssml(self, text: str) -> str:
        """SSML with the voice and a relative speaking rate, e.g. ``+10%``."""
        rate = f"{round((self.speed - 1) * 100):+d}%"
        return (f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="ml-IN">'
                f'<voice name="{xml_escape(self.voice)}"><prosody rate="{rate}">'
                f"{xml_escape(normalize(text))}</prosody></voice></speak>")

    def synthesize(self, text: str, out_path: Path) -> Path:
        try:
            import azure.cognitiveservices.speech as speechsdk
        except ImportError as exc:
            raise TTSError("Install azure-cognitiveservices-speech to use Azure TTS.") from exc
        config = speechsdk.SpeechConfig(subscription=self.key, region=self.region)
        config.speech_synthesis_voice_name = self.voice
        audio = speechsdk.audio.AudioOutputConfig(filename=str(out_path))
        result = speechsdk.SpeechSynthesizer(speech_config=config, audio_config=audio).speak_ssml_async(
            self.ssml(text)).get()
        if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
            raise TTSError(f"Azure TTS failed: {result.reason}")
        return out_path


class PiperTTSProvider(TTSProvider):
    """Offline neural Malayalam voices (Piper "Meera" / "Arjun") run with sherpa-onnx."""

    name = "piper"
    extension = ".wav"
    _engines: dict = {}   # model folder -> loaded engine (loading takes ~1 s)

    def __init__(self, models_dir: Path, voice: str, speed: float = 1.0):
        self.models_dir, self.voice, self.speed = Path(models_dir), voice, check_speed(speed)

    @staticmethod
    def find_voice(models_dir: Path, voice: str) -> Path | None:
        if not Path(models_dir).is_dir():
            return None
        return next((p for p in Path(models_dir).rglob(voice)
                     if p.is_dir() and (p / "tokens.txt").exists() and any(p.glob("*.onnx"))), None)

    def _engine(self):
        folder = self.find_voice(self.models_dir, self.voice)
        if folder is None:
            raise TTSError(f"Piper voice '{self.voice}' not found in {self.models_dir}. "
                           "Run once: python download_voices.py")
        key = str(folder)
        if key not in self._engines:
            try:
                import sherpa_onnx
            except ImportError as exc:
                raise TTSError("Piper needs sherpa-onnx: pip install \"sherpa-onnx>=1.12,<2\"") from exc
            config = sherpa_onnx.OfflineTtsConfig(
                model=sherpa_onnx.OfflineTtsModelConfig(
                    vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                        model=str(next(folder.glob("*.onnx"))), tokens=str(folder / "tokens.txt"),
                        data_dir=str(folder / "espeak-ng-data")),
                    num_threads=4),
                max_num_sentences=1)
            self._engines[key] = sherpa_onnx.OfflineTts(config)
        return self._engines[key]

    def synthesize(self, text: str, out_path: Path) -> Path:
        import wave

        audio = self._engine().generate(normalize(text), sid=0, speed=self.speed)
        if not audio.sample_rate or not len(audio.samples):
            raise TTSError("Piper produced no audio. sherpa-onnx 2.x can't read Malayalam text: "
                           "pip install \"sherpa-onnx>=1.12,<2\"")
        pcm = bytearray()
        for x in audio.samples:
            v = int(max(-1.0, min(1.0, x)) * 32767)
            pcm += v.to_bytes(2, "little", signed=True)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(audio.sample_rate)
            w.writeframes(bytes(pcm))
        return out_path


class SilentTTSProvider(TTSProvider):
    """Offline placeholder so subtitles/editing can be tested without TTS."""

    name = "silent"
    extension = ".wav"

    def __init__(self, speed: float = 1.0):
        self.speed = check_speed(speed)

    def synthesize(self, text: str, out_path: Path) -> Path:
        seconds = estimate_speech_seconds(text) / self.speed
        run_ffmpeg(["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", f"{seconds:.2f}", str(out_path)])
        return out_path


def get_tts_provider(name: str, settings: Settings, gender: str | None = None,
                     speed: float | None = None) -> TTSProvider:
    gender = gender or settings.voice_gender
    if gender not in ("female", "male"):
        raise TTSError(f"Unknown voice gender: {gender}")
    speed = check_speed(settings.voice_speed if speed is None else speed)
    if name == "gtts":
        return GTTSProvider(tld=settings.gtts_tld, gender=gender, male_pitch=settings.gtts_male_pitch,
                            speed=speed)
    if name == "piper":
        return PiperTTSProvider(settings.piper_models_dir, settings.piper_voice(gender), speed=speed)
    if name == "google_cloud":
        return GoogleCloudTTSProvider(voice=settings.google_voice(gender), speaking_rate=speed)
    if name == "azure":
        return AzureTTSProvider(settings.azure_speech_key, settings.azure_speech_region,
                                settings.azure_voice(gender), speed=speed)
    if name == "silent":
        return SilentTTSProvider(speed=speed)
    raise TTSError(f"Unknown TTS provider: {name}")
