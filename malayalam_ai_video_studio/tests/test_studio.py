"""Offline tests. Run from malayalam_ai_video_studio/:
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import Settings  # noqa: E402
from core.models import Scene, ScriptRequest, VideoProject  # noqa: E402
from core.pipeline import Pipeline  # noqa: E402
from core.project_store import ProjectStore  # noqa: E402
from services import subtitle_generator, video_editor  # noqa: E402
from services.runway_client import RunwayClient, RunwayError  # noqa: E402
from services.script_generator import GeneratedScript, ScriptScene, demo_project, generate_script  # noqa: E402
from services.tts_engine import SilentTTSProvider  # noqa: E402
from utils import malayalam_text as mt  # noqa: E402
from utils.ffmpeg_utils import ffmpeg_available, probe_duration  # noqa: E402


class MalayalamTextTests(unittest.TestCase):
    def test_visible_length_ignores_vowel_signs(self):
        # "മഴ" = 2 letters; "കേരളം" has a vowel sign and anusvara (combining marks).
        self.assertEqual(mt.visible_length("മഴ"), 2)
        self.assertLess(mt.visible_length("കേരളം"), len("കേരളം"))

    def test_split_sentences(self):
        text = "മഴ പെയ്യുന്നു. നല്ല തണുപ്പ്! ചായ വേണോ?"
        self.assertEqual(len(mt.split_sentences(text)), 3)

    def test_wrap_never_breaks_words(self):
        text = "തെങ്ങിൻതോപ്പുകളിലൂടെ കാറ്റ് വീശുമ്പോൾ മനസ്സിനും ഒരു കുളിർമ"
        lines = mt.wrap_words(text, 12)
        self.assertEqual(" ".join(lines), text)
        self.assertGreater(len(lines), 1)

    def test_chunks_respect_max_lines(self):
        text = " ".join(["മഴക്കാലം"] * 20)
        for cue in mt.chunk_for_subtitles(text, max_chars=20, max_lines=2):
            self.assertLessEqual(len(cue.split("\n")), 2)

    def test_is_malayalam(self):
        self.assertTrue(mt.is_malayalam("കേരളം സുന്ദരമാണ്"))
        self.assertFalse(mt.is_malayalam("Keralam sundaramanu"))

    def test_normalize_keeps_zwj(self):
        self.assertIn(mt.ZWJ, mt.normalize("ന്‍  "))


class SubtitleTests(unittest.TestCase):
    def setUp(self):
        self.scenes = [
            Scene(0, "ഒന്നാം വാക്യം. രണ്ടാം വാക്യം.", "x", audio_duration=4.0),
            Scene(1, "മൂന്നാം വാക്യം.", "y", audio_duration=2.0),
        ]

    def test_cues_cover_scene_audio_with_padding(self):
        cues = subtitle_generator.build_cues(self.scenes, padding=0.5)
        self.assertEqual(len(cues), 3)
        self.assertAlmostEqual(cues[0].start, 0.0)
        self.assertAlmostEqual(cues[1].end, 4.0, places=2)
        self.assertAlmostEqual(cues[2].start, 4.5, places=2)
        self.assertAlmostEqual(cues[2].end, 6.5, places=2)

    def test_srt_format(self):
        srt = subtitle_generator.to_srt(subtitle_generator.build_cues(self.scenes))
        self.assertIn("00:00:00,000 --> 00:00:02,", srt)
        self.assertTrue(srt.startswith("1\n"))

    def test_ass_has_malayalam_font_and_line_breaks(self):
        cues = [subtitle_generator.SubtitleCue(0, 1.5, "വരി ഒന്ന്\nവരി രണ്ട്")]
        ass = subtitle_generator.to_ass(cues, 1080, 1920)
        self.assertIn("Noto Sans Malayalam", ass)
        self.assertIn(r"വരി ഒന്ന്\Nവരി രണ്ട്", ass)
        self.assertIn("0:00:01.50", ass)


class ScriptGeneratorTests(unittest.TestCase):
    def test_generate_script_with_fake_client(self):
        parsed = GeneratedScript(
            title="ടെസ്റ്റ്", description="വിവരണം", hashtags=["Kerala", "#Malayalam"],
            scenes=[ScriptScene(narration="ഹലോ  കേരളം.", visual_prompt="Kerala beach", duration_seconds=14)],
        )
        fake = mock.MagicMock()
        fake.beta.messages.parse.return_value = SimpleNamespace(stop_reason="end_turn", parsed_output=parsed)
        project = generate_script(ScriptRequest(topic="Kerala"), Settings(), client=fake)
        self.assertEqual(project.scenes[0].narration, "ഹലോ കേരളം.")
        self.assertEqual(project.scenes[0].duration_hint, 10.0)  # clamped
        self.assertEqual(project.hashtags, ["#Kerala", "#Malayalam"])
        kwargs = fake.beta.messages.parse.call_args.kwargs
        self.assertEqual(kwargs["output_format"], GeneratedScript)
        self.assertEqual(kwargs["model"], Settings().claude_model)

    def test_refusal_raises(self):
        from services.script_generator import ScriptGenerationError

        fake = mock.MagicMock()
        fake.beta.messages.parse.return_value = SimpleNamespace(stop_reason="refusal", parsed_output=None)
        with self.assertRaises(ScriptGenerationError):
            generate_script(ScriptRequest(topic="x"), Settings(), client=fake)


class OwnScriptTests(unittest.TestCase):
    SCRIPT = ("രംഗം 1: മഴ പെയ്യുമ്പോൾ കേരളം ഒരു പച്ചപ്പരവതാനി പോലെ തിളങ്ങുന്നു.\n\n"
              "Scene 2 - തെങ്ങിൻതോപ്പുകളിലൂടെ കാറ്റ് വീശുന്നു.\n\n"
              "ഒരു ചൂടുള്ള ചായ കുടിക്കാം.")

    def test_paragraph_split_removes_labels(self):
        from services.script_generator import split_script_into_scenes

        self.assertEqual(split_script_into_scenes(self.SCRIPT), [
            "മഴ പെയ്യുമ്പോൾ കേരളം ഒരു പച്ചപ്പരവതാനി പോലെ തിളങ്ങുന്നു.",
            "തെങ്ങിൻതോപ്പുകളിലൂടെ കാറ്റ് വീശുന്നു.",
            "ഒരു ചൂടുള്ള ചായ കുടിക്കാം.",
        ])

    def test_auto_split_groups_sentences_and_keeps_every_word(self):
        from services.script_generator import split_script_into_scenes

        text = " ".join(["മഴ പെയ്യുന്നു."] * 30)  # one long paragraph
        scenes = split_script_into_scenes(text, "paragraphs")  # falls back to auto
        self.assertGreater(len(scenes), 1)
        self.assertEqual(" ".join(scenes).split(), text.split())
        for scene in scenes:
            self.assertLessEqual(mt.estimate_speech_seconds(scene), 10.5)

    def test_without_claude_keeps_text_and_uses_placeholder(self):
        from services.script_generator import PLACEHOLDER_PROMPT, project_from_own_script

        project = project_from_own_script(self.SCRIPT, Settings(), use_claude=False)
        self.assertEqual(len(project.scenes), 3)
        self.assertTrue(all(s.visual_prompt == PLACEHOLDER_PROMPT for s in project.scenes))
        self.assertEqual(project.title, "മഴ പെയ്യുമ്പോൾ കേരളം ഒരു പച്ചപ്പരവതാനി")
        self.assertTrue(all(3 <= s.duration_hint <= 10 for s in project.scenes))

    def test_with_claude_maps_prompts_by_scene_number(self):
        from services.script_generator import (
            PLACEHOLDER_PROMPT, OwnScriptVisuals, VisualPrompt, project_from_own_script,
        )

        visuals = OwnScriptVisuals(
            title="മഴക്കാലം", description="വിവരണം", hashtags=["Kerala"],
            prompts=[VisualPrompt(scene_number=2, visual_prompt="Palm trees in wind"),
                     VisualPrompt(scene_number=1, visual_prompt="Rain over backwaters"),
                     VisualPrompt(scene_number=9, visual_prompt="ignored")],
        )
        fake = mock.MagicMock()
        fake.beta.messages.parse.return_value = SimpleNamespace(stop_reason="end_turn", parsed_output=visuals)
        project = project_from_own_script(self.SCRIPT, Settings(), title="", client=fake)
        self.assertEqual([s.visual_prompt for s in project.scenes],
                         ["Rain over backwaters", "Palm trees in wind", PLACEHOLDER_PROMPT])
        self.assertEqual(project.scenes[1].narration, "തെങ്ങിൻതോപ്പുകളിലൂടെ കാറ്റ് വീശുന്നു.")
        self.assertEqual((project.title, project.hashtags), ("മഴക്കാലം", ["#Kerala"]))
        sent = fake.beta.messages.parse.call_args.kwargs["messages"][0]["content"]
        self.assertIn("Scene 3: ഒരു ചൂടുള്ള ചായ കുടിക്കാം.", sent)

    def test_user_title_wins(self):
        from services.script_generator import project_from_own_script

        project = project_from_own_script(self.SCRIPT, Settings(), title="എന്റെ വീഡിയോ", use_claude=False)
        self.assertEqual(project.title, "എന്റെ വീഡിയോ")

    def test_empty_and_too_long_rejected(self):
        from services.script_generator import ScriptGenerationError, project_from_own_script

        with self.assertRaises(ScriptGenerationError):
            project_from_own_script("   ", Settings(), use_claude=False)
        with self.assertRaises(ScriptGenerationError):
            project_from_own_script("\n\n".join(["ഒന്ന്."] * 41), Settings(), use_claude=False)


class RunwayClientTests(unittest.TestCase):
    def _client(self, responses):
        session = mock.MagicMock()
        session.headers = {}
        session.request.side_effect = responses
        settings = Settings()
        settings.runway_poll_interval = 0
        return RunwayClient("test-key", settings, session=session), session

    @staticmethod
    def _resp(status, body):
        return SimpleNamespace(status_code=status, json=lambda: body, content=b"x", text=str(body))

    def test_create_and_poll(self):
        client, session = self._client([
            self._resp(200, {"id": "task-1"}),
            self._resp(200, {"status": "RUNNING"}),
            self._resp(200, {"status": "SUCCEEDED", "output": ["https://example.com/v.mp4"]}),
        ])
        task = client.image_to_video("prompt", "https://example.com/i.png", "720:1280", 7)
        self.assertEqual(task, "task-1")
        payload = session.request.call_args_list[0].kwargs["json"]
        self.assertEqual(payload["duration"], 10)
        self.assertEqual(payload["ratio"], "720:1280")
        self.assertEqual(client.wait_for_task(task), ["https://example.com/v.mp4"])
        self.assertEqual(session.headers["X-Runway-Version"], Settings().runway_api_version)

    def test_failed_task_raises(self):
        client, _ = self._client([self._resp(200, {"status": "FAILED", "failure": "bad prompt"})])
        with self.assertRaisesRegex(RunwayError, "bad prompt"):
            client.wait_for_task("t")

    def test_missing_key(self):
        with self.assertRaises(RunwayError):
            RunwayClient("", Settings())


class ProjectStoreTests(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ProjectStore(Path(tmp))
            project = demo_project("", "9:16")
            store.save(project)
            loaded = store.load(project.project_id)
            self.assertEqual(loaded.title, project.title)
            self.assertEqual(loaded.scenes[2].narration, project.scenes[2].narration)
            self.assertEqual(store.list_projects()[0][0], project.project_id)


class FinalCommandTests(unittest.TestCase):
    def test_music_ducking_chain(self):
        args = video_editor.build_final_command(Path("/v.mp4"), Path("/n.wav"), Path("/o.mp4"), 10,
                                                "subtitles.ass", music=Path("/m.mp3"), music_volume=0.2)
        graph = args[args.index("-filter_complex") + 1]
        self.assertIn("ass=subtitles.ass", graph)
        self.assertIn("sidechaincompress", graph)
        self.assertIn("volume=0.20", graph)


class VoiceGenderTests(unittest.TestCase):
    def test_voice_names_per_gender(self):
        from services.tts_engine import GoogleCloudTTSProvider, GTTSProvider, get_tts_provider

        settings = Settings()
        google_f = get_tts_provider("google_cloud", settings, "female")
        google_m = get_tts_provider("google_cloud", settings, "male")
        self.assertIsInstance(google_f, GoogleCloudTTSProvider)
        self.assertEqual(google_f.voice, "ml-IN-Wavenet-A")
        self.assertEqual(google_m.voice, "ml-IN-Wavenet-B")
        with mock.patch.dict("os.environ", {"AZURE_SPEECH_KEY": "test-key"}):
            self.assertEqual(get_tts_provider("azure", settings, "female").voice, "ml-IN-SobhanaNeural")
            self.assertEqual(get_tts_provider("azure", settings, "male").voice, "ml-IN-MidhunNeural")
        gtts_m = get_tts_provider("gtts", settings, "male")
        self.assertIsInstance(gtts_m, GTTSProvider)
        self.assertEqual(gtts_m.gender, "male")

    def test_unknown_gender_rejected(self):
        from services.tts_engine import TTSError, get_tts_provider

        with self.assertRaises(TTSError):
            get_tts_provider("gtts", Settings(), "robot")

    def test_old_project_json_defaults_to_female(self):
        data = demo_project("", "9:16").to_dict()
        data.pop("voice_gender")
        data.pop("voice_used")
        self.assertEqual(VideoProject.from_dict(data).voice_gender, "female")


def _sine_mp3(path: Path, freq: int, seconds: float = 2.0) -> Path:
    from utils.ffmpeg_utils import run_ffmpeg

    run_ffmpeg(["-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=24000:duration={seconds}",
                "-ac", "1", str(path)])
    return path


def _dominant_frequency(path: Path) -> float:
    """Frequency of a pure tone, from its zero crossings (no numpy needed)."""
    import array
    import subprocess

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-ac", "1",
                          "-ar", "44100", "-"], capture_output=True, check=True).stdout
    samples = array.array("h", raw)
    crossings = sum(1 for a, b in zip(samples, samples[1:]) if a < 0 <= b)
    return crossings / (len(samples) / 44100)


@unittest.skipUnless(ffmpeg_available(), "FFmpeg not installed")
class MaleGTTSVoiceTests(unittest.TestCase):
    def test_lower_pitch_keeps_speed(self):
        from services.tts_engine import lower_pitch

        with tempfile.TemporaryDirectory() as tmp:
            src = _sine_mp3(Path(tmp) / "in.mp3", 400)
            out = lower_pitch(src, Path(tmp) / "out.mp3", 0.8)
            self.assertAlmostEqual(probe_duration(out), probe_duration(src), delta=0.1)
            self.assertAlmostEqual(_dominant_frequency(out), 320, delta=10)

    def test_male_gtts_uses_pitch_shift_and_cleans_up(self):
        from services.tts_engine import GTTSProvider

        with tempfile.TemporaryDirectory() as tmp:
            provider = GTTSProvider(gender="male")
            with mock.patch.object(GTTSProvider, "_save", side_effect=lambda text, p: _sine_mp3(p, 300)):
                out = provider.synthesize("നമസ്കാരം", Path(tmp) / "scene.mp3")
            self.assertTrue(out.exists())
            self.assertLess(_dominant_frequency(out), 260)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["scene.mp3"])

    def test_female_gtts_is_unchanged(self):
        from services.tts_engine import GTTSProvider

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(GTTSProvider, "_save", side_effect=lambda text, p: _sine_mp3(p, 300)):
                out = GTTSProvider(gender="female").synthesize("x", Path(tmp) / "scene.mp3")
            self.assertAlmostEqual(_dominant_frequency(out), 300, delta=5)


class SpeakingSpeedTests(unittest.TestCase):
    def test_speed_passed_to_each_engine(self):
        from services.tts_engine import get_tts_provider

        settings = Settings()
        self.assertEqual(get_tts_provider("google_cloud", settings, "female", 1.2).speaking_rate, 1.2)
        self.assertEqual(get_tts_provider("gtts", settings, "male", 0.85).speed, 0.85)
        self.assertEqual(get_tts_provider("silent", settings, "female", 1.5).speed, 1.5)
        with mock.patch.dict("os.environ", {"AZURE_SPEECH_KEY": "test-key"}):
            self.assertEqual(get_tts_provider("azure", settings, "male", 0.75).speed, 0.75)

    def test_out_of_range_speed_rejected(self):
        from services.tts_engine import TTSError, get_tts_provider

        for bad in (0.2, 3.0):
            with self.assertRaises(TTSError):
                get_tts_provider("gtts", Settings(), "female", bad)

    def test_azure_ssml_rate_and_escaping(self):
        from services.tts_engine import AzureTTSProvider

        fast = AzureTTSProvider("k", "centralindia", "ml-IN-MidhunNeural", speed=1.1)
        slow = AzureTTSProvider("k", "centralindia", "ml-IN-MidhunNeural", speed=0.75)
        self.assertIn('<prosody rate="+10%">', fast.ssml("ചായ & കാപ്പി"))
        self.assertIn("ചായ &amp; കാപ്പി", fast.ssml("ചായ & കാപ്പി"))
        self.assertIn('<prosody rate="-25%">', slow.ssml("x"))
        self.assertIn('<voice name="ml-IN-MidhunNeural">', fast.ssml("x"))

    def test_voice_signature_round_trip_and_old_format(self):
        from core.pipeline import parse_voice_signature, voice_signature

        self.assertEqual(parse_voice_signature(voice_signature("gtts", "male", 1.2)), ("gtts", "male", 1.2))
        self.assertEqual(parse_voice_signature("azure:female"), ("azure", "female", 1.0))

    def test_old_project_json_defaults_to_normal_speed(self):
        data = demo_project("", "9:16").to_dict()
        data.pop("voice_speed")
        self.assertEqual(VideoProject.from_dict(data).voice_speed, 1.0)


@unittest.skipUnless(ffmpeg_available(), "FFmpeg not installed")
class SpeedAudioTests(unittest.TestCase):
    def test_faster_speech_keeps_pitch(self):
        from services.tts_engine import adjust_voice

        with tempfile.TemporaryDirectory() as tmp:
            src = _sine_mp3(Path(tmp) / "in.mp3", 400, seconds=3.0)
            out = adjust_voice(src, Path(tmp) / "out.mp3", speed=1.25)
            self.assertAlmostEqual(probe_duration(out), probe_duration(src) / 1.25, delta=0.1)
            self.assertAlmostEqual(_dominant_frequency(out), 400, delta=10)

    def test_male_and_slower_together(self):
        from services.tts_engine import adjust_voice

        with tempfile.TemporaryDirectory() as tmp:
            src = _sine_mp3(Path(tmp) / "in.mp3", 400, seconds=3.0)
            out = adjust_voice(src, Path(tmp) / "out.mp3", pitch=0.8, speed=0.85)
            self.assertAlmostEqual(probe_duration(out), probe_duration(src) / 0.85, delta=0.1)
            self.assertAlmostEqual(_dominant_frequency(out), 320, delta=10)

    def test_gtts_speed_without_male(self):
        from services.tts_engine import GTTSProvider

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(GTTSProvider, "_save", side_effect=lambda text, p: _sine_mp3(p, 300, 3.0)):
                out = GTTSProvider(gender="female", speed=1.5).synthesize("x", Path(tmp) / "scene.mp3")
            self.assertAlmostEqual(probe_duration(out), 2.0, delta=0.1)
            self.assertAlmostEqual(_dominant_frequency(out), 300, delta=10)

    def test_silent_placeholder_shortens_with_speed(self):
        from services.tts_engine import SilentTTSProvider

        with tempfile.TemporaryDirectory() as tmp:
            text = "മഴ പെയ്യുമ്പോൾ കേരളം ഒരു പച്ചപ്പരവതാനി പോലെ തിളങ്ങുന്നു."
            normal = probe_duration(SilentTTSProvider(1.0).synthesize(text, Path(tmp) / "a.wav"))
            fast = probe_duration(SilentTTSProvider(1.25).synthesize(text, Path(tmp) / "b.wav"))
            self.assertAlmostEqual(fast, normal / 1.25, delta=0.05)


class LogoFilterTests(unittest.TestCase):
    def test_positions(self):
        from services.video_editor import LogoOptions

        expected = {
            "top-right": "main_w-overlay_w-43:43",
            "top-left": "43:43",
            "bottom-right": "main_w-overlay_w-43:main_h-overlay_h-43",
            "bottom-left": "43:main_h-overlay_h-43",
        }
        for position, xy in expected.items():
            chain, got = LogoOptions(Path("l.png"), position, 0.15, 0.85).filter("2:v", 1080)
            self.assertEqual(got, xy, position)
        self.assertIn("scale=162:-2", chain)          # 15 % of 1080, even number
        self.assertIn("colorchannelmixer=aa=0.85", chain)

    def test_bad_position(self):
        from services.video_editor import LogoOptions

        with self.assertRaises(ValueError):
            LogoOptions(Path("l.png"), "middle").filter("2:v", 1080)

    def test_logo_input_index_and_order(self):
        from services.video_editor import LogoOptions

        logo = LogoOptions(Path("/logo.png"))
        no_music = video_editor.build_final_command(Path("/v.mp4"), Path("/n.wav"), Path("/o.mp4"), 5,
                                                    "subtitles.ass", logo=logo)
        graph = no_music[no_music.index("-filter_complex") + 1]
        self.assertIn("[2:v]scale=", graph)
        self.assertLess(graph.index("overlay="), graph.index("ass=subtitles.ass"))  # subtitles on top
        with_music = video_editor.build_final_command(Path("/v.mp4"), Path("/n.wav"), Path("/o.mp4"), 5,
                                                      None, music=Path("/m.mp3"), logo=logo)
        graph = with_music[with_music.index("-filter_complex") + 1]
        self.assertIn("[3:v]scale=", graph)
        self.assertIn("[withlogo]null[v]", graph)

    def test_no_logo_keeps_old_graph(self):
        args = video_editor.build_final_command(Path("/v.mp4"), Path("/n.wav"), Path("/o.mp4"), 5, None)
        self.assertIn("[0:v]null[v]", args[args.index("-filter_complex") + 1])


def _pixel(path: Path, x: int, y: int) -> tuple[int, int, int]:
    import subprocess

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"crop=2:2:{x}:{y}",
                          "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return raw[0], raw[1], raw[2]


@unittest.skipUnless(ffmpeg_available(), "FFmpeg not installed")
class LogoRenderTests(unittest.TestCase):
    def test_render_puts_logo_in_chosen_corner(self):
        from utils.ffmpeg_utils import run_ffmpeg

        with tempfile.TemporaryDirectory() as tmp:
            logo = Path(tmp) / "logo.png"
            run_ffmpeg(["-f", "lavfi", "-i", "color=c=red:s=200x100", "-frames:v", "1", str(logo)])
            settings = Settings()
            store = ProjectStore(Path(tmp))
            project = demo_project("", "9:16")
            project.scenes = project.scenes[:1]
            project.logo_path, project.logo_position, project.logo_opacity = str(logo), "top-right", 1.0
            pipe = Pipeline(project, settings, store)
            pipe.generate_voice(provider=SilentTTSProvider())
            out = pipe.render(burn_subtitles=False)
            # Logo: 15 % of 1080 = 162 px wide, 43 px margin -> covers x 875..1036, y 43..123.
            r, g, b = _pixel(out, 950, 80)
            self.assertGreater(r, 180)
            self.assertLess(g, 80)
            r, g, b = _pixel(out, 100, 80)      # top-left stays dark
            self.assertLess(r, 60)

            preview = pipe.preview_logo()
            r, g, b = _pixel(preview, 950, 80)
            self.assertGreater(r, 180)


class BatchHelperTests(unittest.TestCase):
    def test_parse_topics(self):
        from services.batch import parse_topics

        text = "മഴക്കാലം\n\n- Onam sadya\n# comment\nമഴക്കാലം\n  • Munnar  \n"
        self.assertEqual(parse_topics(text), ["മഴക്കാലം", "Onam sadya", "Munnar"])

    def test_clip_estimate(self):
        from services.batch import BatchOptions, estimate_runway_clips

        self.assertEqual(estimate_runway_clips(3, BatchOptions(use_mock_video=True)), 0)
        self.assertEqual(estimate_runway_clips(3, BatchOptions(use_mock_video=False, num_scenes=5)), 15)

    def test_safe_filename_keeps_malayalam(self):
        from services.batch import safe_filename

        self.assertEqual(safe_filename("കേരളത്തിലെ മഴക്കാലം: 2026!"), "കേരളത്തിലെ_മഴക്കാലം_2026")
        self.assertEqual(safe_filename("???"), "video")

    def test_limits(self):
        from services.batch import BatchOptions, run_batch

        with tempfile.TemporaryDirectory() as tmp:
            store = ProjectStore(Path(tmp))
            with self.assertRaises(ValueError):
                run_batch([], BatchOptions(), Settings(), store)
            with self.assertRaises(ValueError):
                run_batch([f"t{i}" for i in range(21)], BatchOptions(), Settings(), store)


@unittest.skipUnless(ffmpeg_available(), "FFmpeg not installed")
class BatchRunTests(unittest.TestCase):
    def test_batch_continues_after_a_failure(self):
        import csv
        import zipfile

        from services.batch import BatchOptions, run_batch, zip_videos
        from services.script_generator import ScriptGenerationError

        def fake_script(req, settings):
            if req.topic == "bad topic":
                raise ScriptGenerationError("Claude declined this topic.")
            project = demo_project(req.topic, settings.aspect)
            project.title = f"വീഡിയോ {req.topic}"
            project.scenes = project.scenes[:2]
            return project

        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings()
            store = ProjectStore(Path(tmp))
            options = BatchOptions(tts_provider="silent", voice_gender="male", voice_speed=1.2,
                                   burn_subtitles=True, use_mock_video=True)
            steps = []
            results, batch_dir = run_batch(["one", "bad topic", "two"], options, settings, store,
                                           progress=lambda m, f: steps.append(f), script_fn=fake_script)
            self.assertEqual([r.status for r in results], ["done", "failed", "done"])
            self.assertIn("declined", results[1].error)
            self.assertTrue(all(Path(r.video_path).exists() for r in results if r.status == "done"))
            self.assertEqual(steps[-1], 1.0)
            self.assertEqual(steps, sorted(steps))  # progress only moves forward
            saved = store.load(results[0].project_id)
            self.assertEqual((saved.voice_gender, saved.voice_speed), ("male", 1.2))

            with open(batch_dir / "summary.csv", encoding="utf-8-sig") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual([r["status"] for r in rows], ["done", "failed", "done"])

            with zipfile.ZipFile(zip_videos(results, batch_dir)) as zf:
                self.assertEqual(sorted(zf.namelist()),
                                 ["01_വീഡിയോ_one.jpg", "01_വീഡിയോ_one.mp4",
                                  "03_വീഡിയോ_two.jpg", "03_വീഡിയോ_two.mp4", "summary.csv"])
            self.assertEqual(rows[0]["cover"], "cover.jpg")


class CoverTextTests(unittest.TestCase):
    def test_cover_ass_wraps_and_escapes_title(self):
        ass = subtitle_generator.cover_ass("മൂന്നാർ യാത്ര {അറിയേണ്ടതെല്ലാം} 2026", 1080, 1920,
                                           position="top", colour="white")
        dialogue = [line for line in ass.splitlines() if line.startswith("Dialogue:")]
        self.assertEqual(len(dialogue), 1)
        self.assertNotIn("{", dialogue[0].split(",,", 1)[1])   # braces would start ASS override tags
        self.assertIn(r"\N", dialogue[0])                       # wrapped onto several lines
        style = next(line for line in ass.splitlines() if line.startswith("Style: Cover"))
        fields = style.split(",")
        self.assertEqual(fields[3], "&H00FFFFFF")               # white text
        self.assertEqual(fields[15], "3")                       # opaque box behind the text
        self.assertEqual(fields[18], "8")                       # top centre

    def test_cover_lines_respect_width_and_limit(self):
        lines = subtitle_generator.cover_title_lines("ഒന്ന് രണ്ട് മൂന്ന് നാല് അഞ്ച് ആറ് ഏഴ് എട്ട് ഒമ്പത് പത്ത്",
                                                     1080, 1920)
        self.assertLessEqual(len(lines), 4)
        self.assertTrue(all(subtitle_generator._glyph_width(line) <= subtitle_generator._cover_line_limit(1080, 1920) or " " not in line for line in lines))
        # Vowel signs take space on screen, so this title needs two lines on 9:16.
        self.assertEqual(subtitle_generator.cover_title_lines("കേരളത്തിലെ മഴക്കാലം", 1080, 1920),
                         ["കേരളത്തിലെ", "മഴക്കാലം"])
        # A line break typed by the user is kept.
        self.assertEqual(subtitle_generator.cover_title_lines("കേരളം\nമഴ", 1920, 1080), ["കേരളം", "മഴ"])

    def test_cover_rejects_empty_title_and_bad_position(self):
        with self.assertRaises(ValueError):
            subtitle_generator.cover_ass("   ", 1080, 1920)
        with self.assertRaises(ValueError):
            subtitle_generator.cover_ass("കേരളം", 1080, 1920, position="middle")

    def test_new_cover_fields_load_from_old_projects(self):
        old = demo_project("x", "9:16").to_dict()
        for key in ("cover_path", "cover_title", "cover_scene", "cover_time", "cover_position", "cover_colour"):
            old.pop(key)
        project = VideoProject.from_dict(old)
        self.assertEqual((project.cover_title, project.cover_position, project.cover_colour),
                         (None, "center", "yellow"))


def _yellow_pixels(path: Path, width: int, height: int) -> list[tuple[int, int]]:
    """(x, y) of bright yellow (title text) pixels, after scaling the image to width x height."""
    import subprocess

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={width}:{height}",
                          "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return [((i // 3) % width, (i // 3) // width) for i in range(0, len(raw), 3)
            if raw[i] > 200 and raw[i + 1] > 170 and raw[i + 2] < 90]


def _yellow_rows(path: Path, width: int, height: int) -> list[int]:
    """Rows (in tenths of the height) that contain title text."""
    return sorted({y * 10 // height for _, y in _yellow_pixels(path, width, height)})


@unittest.skipUnless(ffmpeg_available(), "FFmpeg not installed")
class CoverRenderTests(unittest.TestCase):
    def test_cover_is_full_size_with_title_where_chosen(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ProjectStore(Path(tmp))
            project = demo_project("x", "9:16")
            project.scenes[0].clip_path = None          # no clip: dark background
            store.save(project)
            pipe = Pipeline(project, Settings(), store)

            cover = pipe.make_cover()
            self.assertEqual(Path(project.cover_path), cover)
            import subprocess

            size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                   "stream=width,height", "-of", "csv=p=0", str(cover)],
                                  capture_output=True, text=True, check=True).stdout.strip()
            self.assertEqual(size, "1080,1920")
            self.assertTrue(set(_yellow_rows(cover, 216, 384)) <= {4, 5})   # title in the middle
            self.assertTrue(_yellow_rows(cover, 216, 384))

            project.cover_position = "top"
            project.cover_title = "മഴ"
            self.assertTrue(set(_yellow_rows(pipe.make_cover(), 216, 384)) <= {0, 1, 2})
            self.assertEqual(store.load(project.project_id).cover_position, "top")

    def test_long_titles_stay_inside_the_frame_in_every_format(self):
        from config import ASPECT_PRESETS

        with tempfile.TemporaryDirectory() as tmp:
            for aspect, preset in ASPECT_PRESETS.items():
                w, h = preset["width"], preset["height"]
                for title in ("മൂന്നാർ യാത്ര: അറിയേണ്ടതെല്ലാം ഒറ്റനോട്ടത്തിൽ", "ഉത്തരവാദിത്വപ്പെട്ടവർക്കെല്ലാം"):
                    ass = Path(tmp) / "cover.ass"
                    ass.write_text(subtitle_generator.cover_ass(title, w, h), encoding="utf-8")
                    out = video_editor.make_cover(None, 0, ass, Path(tmp) / "cover.jpg", w, h)
                    sw, sh = w // 5, h // 5
                    xs = [x for x, _ in _yellow_pixels(out, sw, sh)]
                    self.assertTrue(xs, f"{aspect}: no title drawn")
                    self.assertGreater(min(xs), sw * 0.03, f"{aspect}: {title} touches the left edge")
                    self.assertLess(max(xs), sw * 0.97, f"{aspect}: {title} touches the right edge")

    def test_cover_uses_frame_from_chosen_scene_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ProjectStore(Path(tmp))
            project = demo_project("x", "16:9")
            store.save(project)
            pipe = Pipeline(project, Settings(), store)
            project.cover_scene, project.cover_position = 1, "bottom"
            plain = _pixel(pipe.make_cover(), 960, 300)          # no clip yet: dark frame
            pipe.generate_clip(1, use_mock=True)
            project.cover_time = 99.0                            # past the clip end: clamped
            from_clip = _pixel(pipe.make_cover(), 960, 300)
            self.assertEqual(plain, (0x22, 0x22, 0x22))
            self.assertNotEqual(from_clip, plain)


class AnimatedVisualTests(unittest.TestCase):
    def test_headline_is_first_words_of_first_sentence(self):
        from services.animated_visuals import headline_for

        self.assertEqual(headline_for("കേരളം സുന്ദരമാണ്. മഴ പെയ്യുന്നു."), "കേരളം സുന്ദരമാണ്")
        long = headline_for("ഒന്ന് രണ്ട് മൂന്ന് നാല് അഞ്ച് ആറ് ഏഴ്.")
        self.assertEqual(long, "ഒന്ന് രണ്ട് മൂന്ന് നാല് അഞ്ച്…")
        self.assertEqual(headline_for(""), "")
        self.assertEqual(headline_for("ഒരു ചായയും കുറച്ച് പഴം പൊരിയും, മഴക്കാലത്തിന്റെ രുചി."),
                         "ഒരു ചായയും കുറച്ച് പഴം പൊരിയും…")

    def test_ass_has_animated_headline_bar_and_dots(self):
        from services.animated_visuals import animated_ass

        ass = animated_ass("കേരളം {മഴ}", 1080, 1920, 5.0, index=2)
        head = [line for line in ass.splitlines() if line.startswith("Dialogue: 2,")]
        self.assertEqual(len(head), 1)
        self.assertIn(r"\fad(250,300)", head[0])
        self.assertIn("കേരളം (മഴ)", head[0])            # braces escaped
        self.assertIn("0:00:05.00", head[0])
        self.assertEqual(sum(line.startswith("Dialogue: 0,") for line in ass.splitlines()), 14)
        self.assertIn(r"\t(0,450,\fscx100)", ass)       # growing accent bar

    def test_animated_batch_needs_no_runway_clips(self):
        from services.batch import BatchOptions, estimate_runway_clips

        self.assertEqual(estimate_runway_clips(3, BatchOptions(use_mock_video=False, runway_mode="animated")), 0)
        self.assertEqual(estimate_runway_clips(3, BatchOptions(use_mock_video=False, num_scenes=4)), 12)


@unittest.skipUnless(ffmpeg_available(), "FFmpeg not installed")
class AnimatedRenderTests(unittest.TestCase):
    def test_animated_clips_follow_scene_length_and_text(self):
        from services.animated_visuals import TASK_ID

        with tempfile.TemporaryDirectory() as tmp:
            store = ProjectStore(Path(tmp))
            project = demo_project("x", "16:9")
            project.scenes = project.scenes[:2]
            store.save(project)
            settings = Settings()
            pipe = Pipeline(project, settings, store)
            errors = pipe.generate_all_clips(use_mock=False, mode="animated")   # no Runway key needed
            self.assertEqual(errors, [])
            first = project.scenes[0]
            self.assertEqual(first.runway_task_id, TASK_ID)
            self.assertAlmostEqual(probe_duration(Path(first.clip_path)), pipe.scene_seconds(first), delta=0.1)

            # Longer voice-over and new text after the clips were made: render remakes them.
            first.audio_duration = 7.0
            first.on_screen_text = "പുതിയ തലക്കെട്ട്"
            pipe.generate_voice(provider=SilentTTSProvider())
            for scene in project.scenes:
                scene.audio_duration = 7.0
            out = pipe.render(burn_subtitles=False)
            self.assertAlmostEqual(probe_duration(Path(first.clip_path)), 7.0 + settings.scene_padding, delta=0.1)
            self.assertIn("പുതിയ തലക്കെട്ട്", Path(first.clip_path).with_suffix(".ass").read_text(encoding="utf-8"))
            self.assertAlmostEqual(probe_duration(out), 2 * (7.0 + settings.scene_padding), delta=0.3)


def _piper_ready() -> bool:
    from services.tts_engine import PiperTTSProvider

    try:
        import sherpa_onnx
    except ImportError:
        return False
    st = Settings()
    return (int(sherpa_onnx.__version__.split(".")[0]) < 2 and ffmpeg_available()
            and all(PiperTTSProvider.find_voice(st.piper_models_dir, v)
                    for v in (st.piper_voice_female, st.piper_voice_male)))


class PiperProviderTests(unittest.TestCase):
    def test_gender_picks_meera_or_arjun(self):
        from services.tts_engine import PiperTTSProvider, get_tts_provider

        st = Settings()
        female = get_tts_provider("piper", st, "female", 1.2)
        male = get_tts_provider("piper", st, "male")
        self.assertIsInstance(female, PiperTTSProvider)
        self.assertIn("meera", female.voice)
        self.assertIn("arjun", male.voice)
        self.assertEqual(female.speed, 1.2)

    def test_missing_voices_explain_how_to_download(self):
        from services.setup_check import SKIP, check_piper
        from services.tts_engine import PiperTTSProvider, TTSError

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(TTSError) as ctx:
                PiperTTSProvider(Path(tmp), "vits-piper-ml_IN-meera-medium").synthesize("നമസ്കാരം", Path(tmp) / "a.wav")
            self.assertIn("download_voices.py", str(ctx.exception))
            with mock.patch.dict("os.environ", {"PIPER_MODELS_DIR": tmp}):
                self.assertEqual(check_piper(Settings()).status, SKIP)


@unittest.skipUnless(_piper_ready(), "Piper voices not downloaded (python download_voices.py)")
class PiperSpeechTests(unittest.TestCase):
    def test_meera_and_arjun_speak_and_speed_shortens(self):
        from services.tts_engine import get_tts_provider

        st = Settings()
        text = "നമസ്കാരം, ഇത് ഒരു പരീക്ഷണമാണ്."
        with tempfile.TemporaryDirectory() as tmp:
            lengths = {}
            for gender, speed in (("female", 1.0), ("male", 1.0), ("male", 1.4)):
                out = get_tts_provider("piper", st, gender, speed).synthesize(text, Path(tmp) / f"{gender}{speed}.wav")
                lengths[(gender, speed)] = probe_duration(out)
            self.assertTrue(all(1.0 < d < 6.0 for d in lengths.values()), lengths)
            self.assertLess(lengths[("male", 1.4)], lengths[("male", 1.0)] * 0.9)

    def test_pipeline_voice_over_with_piper(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ProjectStore(Path(tmp))
            project = demo_project("x", "9:16")
            project.scenes = project.scenes[:2]
            store.save(project)
            Pipeline(project, Settings(), store).generate_voice("piper", gender="male")
            self.assertTrue(all(s.audio_duration and s.audio_duration > 1 for s in project.scenes))
            self.assertEqual(project.voice_used, "piper:male:1.00")


class SetupCheckTests(unittest.TestCase):
    KEY = "test-secret-value-123"

    def _settings(self, **env):
        return mock.patch.dict("os.environ", env, clear=False)

    @staticmethod
    def _resp(status, body=None, text=""):
        return SimpleNamespace(status_code=status, json=lambda: body or {}, text=text)

    def test_claude_ok_and_rejected(self):
        import anthropic
        import httpx2

        from services import setup_check

        fake = mock.MagicMock()
        fake.models.retrieve.return_value = SimpleNamespace(id="claude-opus-5-5")
        with self._settings(ANTHROPIC_API_KEY=self.KEY):
            self.assertEqual(setup_check.check_claude(Settings(), client=fake).status, setup_check.OK)
            request = httpx2.Request("GET", "https://api.anthropic.com/v1/models/x")
            fake.models.retrieve.side_effect = anthropic.AuthenticationError(
                "bad key", response=httpx2.Response(401, request=request), body=None)
            result = setup_check.check_claude(Settings(), client=fake)
        self.assertEqual(result.status, setup_check.FAIL)
        self.assertIn("rejected", result.detail)

    def test_runway_responses(self):
        from services import setup_check

        cases = [
            (self._resp(200, {"creditBalance": 250}), setup_check.OK, "250 credits"),
            (self._resp(200, {"creditBalance": 0}), setup_check.WARN, "0 credits"),
            (self._resp(401), setup_check.FAIL, "rejected"),
            (self._resp(404), setup_check.WARN, "wasn't found"),
            (self._resp(500, text="boom"), setup_check.FAIL, "500"),
        ]
        with self._settings(RUNWAYML_API_SECRET=self.KEY):
            for response, status, words in cases:
                session = mock.MagicMock()
                session.get.return_value = response
                result = setup_check.check_runway(Settings(), session=session)
                self.assertEqual(result.status, status, words)
                self.assertIn(words, result.detail)
            headers = session.get.call_args.kwargs["headers"]
            self.assertEqual(headers["X-Runway-Version"], Settings().runway_api_version)

    def test_missing_keys_are_skipped(self):
        from services import setup_check

        settings = Settings()
        with mock.patch.object(Settings, "anthropic_api_key", None), \
                mock.patch.object(Settings, "runway_api_key", None):
            self.assertEqual(setup_check.check_claude(settings).status, setup_check.SKIP)
            self.assertEqual(setup_check.check_runway(settings).status, setup_check.SKIP)

    def test_gtts_failure_is_reported_not_raised(self):
        from gtts.tts import gTTSError

        from services import setup_check

        with mock.patch("gtts.gTTS.save", side_effect=gTTSError("offline")):
            self.assertEqual(setup_check.check_gtts(Settings()).status, setup_check.FAIL)

    def test_report_never_contains_key(self):
        from services import setup_check

        session = mock.MagicMock()
        session.get.return_value = self._resp(401)
        with self._settings(RUNWAYML_API_SECRET=self.KEY):
            text = setup_check.as_text([setup_check.check_runway(Settings(), session=session)])
        self.assertNotIn(self.KEY, text)
        self.assertTrue(text.startswith("❌ Runway (video)"))

    @unittest.skipUnless(ffmpeg_available(), "FFmpeg not installed")
    def test_ffmpeg_check(self):
        from services import setup_check

        self.assertIn(setup_check.check_ffmpeg().status, (setup_check.OK, setup_check.WARN))


@unittest.skipUnless(ffmpeg_available(), "FFmpeg not installed")
class EndToEndMockTests(unittest.TestCase):
    def test_full_pipeline_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = Settings()
            settings.output_dir = Path(tmp)
            settings.aspect = "9:16"
            store = ProjectStore(Path(tmp))
            project = demo_project("", "9:16")
            project.scenes = project.scenes[:2]
            pipe = Pipeline(project, settings, store)
            self.assertEqual(pipe.generate_all_clips(use_mock=True), [])
            pipe.generate_voice(provider=SilentTTSProvider(1.1), gender="male", speed=1.1)
            saved = store.load(project.project_id)
            self.assertEqual((saved.voice_gender, saved.voice_speed), ("male", 1.1))
            self.assertEqual(project.voice_used, "silent:male:1.10")
            pipe.generate_subtitles()
            out = pipe.render(burn_subtitles=True)
            self.assertTrue(out.exists())
            expected = sum(s.audio_duration + settings.scene_padding for s in project.scenes)
            self.assertAlmostEqual(probe_duration(out), expected, delta=0.25)


if __name__ == "__main__":
    unittest.main()
