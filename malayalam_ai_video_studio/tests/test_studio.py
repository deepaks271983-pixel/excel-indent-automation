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
            pipe.generate_voice(provider=SilentTTSProvider())
            pipe.generate_subtitles()
            out = pipe.render(burn_subtitles=True)
            self.assertTrue(out.exists())
            expected = sum(s.audio_duration + settings.scene_padding for s in project.scenes)
            self.assertAlmostEqual(probe_duration(out), expected, delta=0.25)


if __name__ == "__main__":
    unittest.main()
