"""Malayalam AI Video Studio — Streamlit app.

Run from this folder (so Streamlit finds .streamlit/secrets.toml here):
    cd malayalam_ai_video_studio
    streamlit run app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import streamlit as st  # noqa: E402

from config import ASPECT_PRESETS, DEFAULT_ASPECT, TTS_PROVIDERS, VOICE_GENDERS, Settings  # noqa: E402
from core.models import Scene, ScriptRequest, VideoProject  # noqa: E402
from core.pipeline import Pipeline, parse_voice_signature, voice_signature  # noqa: E402
from core.project_store import ProjectStore  # noqa: E402
from services.video_editor import LOGO_EXTENSIONS, LOGO_POSITIONS  # noqa: E402
from services.script_generator import (  # noqa: E402
    SPLIT_MODES, TONES, ScriptGenerationError, demo_project, generate_script, project_from_own_script,
    split_script_into_scenes,
)
from utils.ffmpeg_utils import ffmpeg_available  # noqa: E402
from utils.malayalam_text import estimate_speech_seconds  # noqa: E402
from utils.logging_setup import setup_logging  # noqa: E402

setup_logging()
st.set_page_config(page_title="Malayalam AI Video Studio", page_icon="🎬", layout="wide")

settings = Settings()
store = ProjectStore(settings.output_dir)

TTS_LABELS = {"gtts": "gTTS (free)", "google_cloud": "Google Cloud TTS",
              "azure": "Azure Speech", "silent": "Silent placeholder (offline test)"}
GENDER_LABELS = {"female": "👩 Female (സ്ത്രീ)", "male": "👨 Male (പുരുഷൻ)"}
SPEED_STEPS = [0.75, 0.85, 0.9, 1.0, 1.1, 1.2, 1.3, 1.5]


def speed_label(speed: float) -> str:
    note = "normal" if speed == 1.0 else ("slower" if speed < 1.0 else "faster")
    return f"{speed:g}× ({note})"


def voice_name(engine: str, gender: str) -> str:
    """Human-readable voice used for an engine + gender."""
    if engine == "google_cloud":
        return settings.google_voice(gender)
    if engine == "azure":
        return settings.azure_voice(gender)
    if engine == "gtts":
        return "gTTS Malayalam" + (" (pitch lowered)" if gender == "male" else "")
    return "silence"


# ---------------------------------------------------------------- helpers
def current_project() -> VideoProject | None:
    return st.session_state.get("project")


def set_project(project: VideoProject) -> None:
    st.session_state["project"] = project
    store.save(project)


def pipeline() -> Pipeline:
    return Pipeline(current_project(), settings, store)


def progress_ui():
    bar = st.progress(0.0)
    text = st.empty()

    def update(msg: str, frac: float) -> None:
        bar.progress(min(max(frac, 0.0), 1.0))
        text.caption(msg)

    return update


def file_download(label: str, path: str | None, mime: str, key: str) -> None:
    if path and Path(path).exists():
        st.download_button(label, Path(path).read_bytes(), file_name=Path(path).name, mime=mime, key=key)


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("🎬 Malayalam AI Video Studio")

    st.subheader("API keys")
    for name, ok in settings.secret_status().items():
        st.write(("✅ " if ok else "❌ ") + f"`{name}`")
    st.write(("✅ " if ffmpeg_available() else "❌ ") + "FFmpeg")
    st.caption("Keys are read from environment variables or `.streamlit/secrets.toml`. "
               "Values are never shown.")

    st.subheader("Project")
    projects = store.list_projects()
    choice = st.selectbox(
        "Open a saved project", ["—"] + [pid for pid, _ in projects],
        format_func=lambda pid: pid if pid == "—" else f"{dict(projects)[pid]}  ({pid})",
    )
    if st.button("Open", disabled=choice == "—"):
        st.session_state["project"] = store.load(choice)
        st.rerun()

    st.subheader("Options")
    aspect_keys = list(ASPECT_PRESETS)
    aspect = st.selectbox("Video format", aspect_keys, index=aspect_keys.index(DEFAULT_ASPECT),
                          format_func=lambda a: ASPECT_PRESETS[a]["label"])
    settings.aspect = aspect
    tts_name = st.selectbox("Voice-over engine", TTS_PROVIDERS,
                            index=TTS_PROVIDERS.index(settings.tts_provider)
                            if settings.tts_provider in TTS_PROVIDERS else 0,
                            format_func=TTS_LABELS.get)
    use_mock = st.toggle("Mock video mode (no Runway credits)", value=not settings.runway_api_key,
                         help="Creates coloured placeholder clips with FFmpeg instead of calling Runway.")
    runway_mode = st.radio("Runway generation", ["image_to_video", "text_to_video"],
                           format_func={"image_to_video": "Keyframe image → video",
                                        "text_to_video": "Text → video"}.get,
                           disabled=use_mock)

st.title("Malayalam AI Video Studio")
project = current_project()
if project:
    st.caption(f"Project **{project.title}** · `{project.project_id}` · {project.aspect} · "
               f"{len(project.scenes)} scenes · ~{project.total_duration:.0f}s")

tab_script, tab_visuals, tab_voice, tab_subs, tab_render = st.tabs(
    ["1 · Script", "2 · Visuals (Runway)", "3 · Voice-over", "4 · Subtitles", "5 · Edit & Export"])

# ---------------------------------------------------------------- 1. script
with tab_script:
    source = st.radio("Script", ["claude", "own"], horizontal=True,
                      format_func={"claude": "✨ Generate with Claude", "own": "✍ Use my own script"}.get)

    if source == "claude":
        with st.form("script_form"):
            topic = st.text_input("Topic (Malayalam or English)", placeholder="ഉദാ: കേരളത്തിലെ മഴക്കാല യാത്രകൾ")
            c1, c2, c3 = st.columns(3)
            tone = c1.selectbox("Tone", TONES)
            target = c2.slider("Length (seconds)", 15, 180, 45, step=5)
            n_scenes = c3.slider("Scenes", 2, 15, 6)
            audience = st.text_input("Audience", "general Malayali audience")
            extra = st.text_area("Extra instructions (optional)", height=80)
            c4, c5 = st.columns(2)
            do_generate = c4.form_submit_button("✨ Generate with Claude", type="primary")
            do_demo = c5.form_submit_button("Load demo script (offline)")

        if do_generate:
            req = ScriptRequest(topic=topic, tone=tone, audience=audience, target_seconds=target,
                                num_scenes=n_scenes, extra_instructions=extra)
            with st.spinner("Writing script with Claude…"):
                try:
                    set_project(generate_script(req, settings))
                    st.rerun()
                except ScriptGenerationError as exc:
                    st.error(str(exc))
        if do_demo:
            set_project(demo_project(topic, aspect))
            st.rerun()
    else:
        st.caption("Paste your Malayalam narration. Your words are used exactly as written; "
                   "Claude only adds the English visual prompts, a title and hashtags.")
        own_title = st.text_input("Video title (optional)")
        own_text = st.text_area(
            "Your script", height=220, key="own_script_text",
            placeholder="രംഗം 1: മഴ പെയ്യുമ്പോൾ കേരളം ഒരു പച്ചപ്പരവതാനി പോലെ തിളങ്ങുന്നു.\n\n"
                        "രംഗം 2: തെങ്ങിൻതോപ്പുകളിലൂടെ കാറ്റ് വീശുന്നു.")
        mode = st.radio("Scenes", list(SPLIT_MODES), format_func=SPLIT_MODES.get)
        has_key = bool(settings.anthropic_api_key)
        use_claude = st.checkbox("Write visual prompts with Claude", value=has_key, disabled=not has_key,
                                 help=None if has_key else "Add ANTHROPIC_API_KEY to enable. Without it, "
                                 "a simple placeholder prompt is used and you can edit each one below.")
        if own_text.strip():
            preview = split_script_into_scenes(own_text, mode)
            st.caption(f"→ {len(preview)} scene(s), about "
                       f"{sum(min(max(round(estimate_speech_seconds(n)), 3), 10) for n in preview)} seconds.")
        if st.button("✍ Create project from my script", type="primary"):
            with st.spinner("Preparing scenes…" + (" Claude is writing the visual prompts." if use_claude else "")):
                try:
                    set_project(project_from_own_script(own_text, settings, own_title, mode,
                                                        use_claude=use_claude and has_key))
                    st.rerun()
                except ScriptGenerationError as exc:
                    st.error(str(exc))

    project = current_project()
    if project:
        st.divider()
        st.subheader("Edit script")
        project.title = st.text_input("Title", project.title)
        project.description = st.text_area("Description / caption", project.description, height=70)
        tags = st.text_input("Hashtags", " ".join(project.hashtags))
        project.hashtags = tags.split()

        for i, scene in enumerate(project.scenes):
            with st.expander(f"Scene {i + 1}", expanded=i == 0):
                scene.narration = st.text_area("Narration (Malayalam)", scene.narration, key=f"nar_{scene.uid}")
                scene.visual_prompt = st.text_area("Visual prompt (English, for Runway)", scene.visual_prompt,
                                                   key=f"vis_{scene.uid}")
                scene.duration_hint = float(st.slider("Duration hint (s)", 3, 10, int(scene.duration_hint),
                                                      key=f"dur_{scene.uid}"))
                if st.button("🗑 Remove scene", key=f"del_{scene.uid}"):
                    project.scenes.pop(i)
                    for j, s in enumerate(project.scenes):
                        s.index = j
                    set_project(project)
                    st.rerun()
        c1, c2 = st.columns(2)
        if c1.button("➕ Add scene"):
            project.scenes.append(Scene(index=len(project.scenes), narration="", visual_prompt=""))
            set_project(project)
            st.rerun()
        if c2.button("💾 Save script", type="primary"):
            set_project(project)
            st.success("Saved. Narration changed? Re-run voice-over and subtitles.")
        file_download("⬇ Script JSON", str(store.project_dir(project) / "project.json"),
                      "application/json", "dl_json")

# ---------------------------------------------------------------- 2. visuals
with tab_visuals:
    project = current_project()
    if not project:
        st.info("Create or open a project first.")
    else:
        if not use_mock and not settings.runway_api_key:
            st.warning("RUNWAYML_API_SECRET is not set — switch on mock mode or add the key.")
        st.caption("Each scene becomes one clip. Optionally upload a reference image per scene "
                   "(used for image → video).")
        for i, scene in enumerate(project.scenes):
            with st.container(border=True):
                c1, c2 = st.columns([2, 1])
                c1.markdown(f"**Scene {i + 1}** — {scene.visual_prompt or '_no prompt_'}")
                upload = c1.file_uploader("Reference image", type=["png", "jpg", "jpeg", "webp"],
                                          key=f"img_{scene.uid}")
                if upload is not None:
                    dest = store.path(project, "uploads", f"scene_{scene.uid}{Path(upload.name).suffix.lower()}")
                    dest.write_bytes(upload.getvalue())
                    scene.reference_image = str(dest)
                    store.save(project)
                if c1.button("🎥 Generate this clip", key=f"gen_{scene.uid}"):
                    status = c1.empty()
                    try:
                        pipeline().generate_clip(i, use_mock, runway_mode,
                                                 on_status=lambda s, p: status.caption(f"Runway: {s}"))
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001 - show any failure to the user
                        c1.error(str(exc))
                if scene.clip_path and Path(scene.clip_path).exists():
                    c2.video(scene.clip_path)
        c1, c2 = st.columns(2)
        if c1.button("🎥 Generate all missing clips", type="primary"):
            errors = pipeline().generate_all_clips(use_mock, runway_mode, progress_ui())
            for e in errors:
                st.error(e)
            if not errors:
                st.rerun()
        if c2.button("♻ Regenerate all clips"):
            errors = pipeline().generate_all_clips(use_mock, runway_mode, progress_ui(), only_missing=False)
            for e in errors:
                st.error(e)

# ---------------------------------------------------------------- 3. voice
with tab_voice:
    project = current_project()
    if not project:
        st.info("Create or open a project first.")
    else:
        gender = st.radio("Voice", VOICE_GENDERS, horizontal=True, format_func=GENDER_LABELS.get,
                          index=VOICE_GENDERS.index(project.voice_gender)
                          if project.voice_gender in VOICE_GENDERS else 0,
                          key=f"gender_{project.project_id}")
        current_speed = min(SPEED_STEPS, key=lambda v: abs(v - float(project.voice_speed)))
        speed = st.select_slider("Speaking speed", SPEED_STEPS, value=current_speed,
                                 format_func=speed_label, key=f"speed_{project.project_id}",
                                 help="Slower is easier to follow; faster fits more words in a short video.")
        if gender != project.voice_gender or speed != project.voice_speed:
            project.voice_gender, project.voice_speed = gender, speed
            store.save(project)
        st.caption(f"Engine: **{TTS_LABELS[tts_name]}** · voice: `{voice_name(tts_name, gender)}`. "
                   "Scene length follows the narration length.")
        if tts_name == "gtts" and gender == "male":
            st.info("gTTS has only one Malayalam voice (female). **Male** lowers its pitch, which "
                    "sounds less natural. For a real male voice, choose **Azure Speech** "
                    "(ml-IN-MidhunNeural) or **Google Cloud TTS** (ml-IN-Wavenet-B) in the sidebar.")
        if project.voice_used and (parse_voice_signature(project.voice_used)
                                   != parse_voice_signature(voice_signature(tts_name, gender, speed))):
            used_engine, used_gender, used_speed = parse_voice_signature(project.voice_used)
            st.warning(f"The current voice-over was made with {TTS_LABELS.get(used_engine, used_engine)} · "
                       f"{GENDER_LABELS.get(used_gender, used_gender)} · {speed_label(used_speed)}. "
                       "Generate again to use the new settings.")
        c1, c2 = st.columns([1, 2])
        if c1.button("▶ Preview voice"):
            try:
                with st.spinner("Making a short sample…"):
                    st.session_state["preview_audio"] = str(pipeline().preview_voice(tts_name, gender, speed=speed))
            except Exception as exc:  # noqa: BLE001
                st.error(str(exc))
        preview = st.session_state.get("preview_audio")
        if preview and Path(preview).exists():
            c2.audio(preview)
        if st.button("🎙 Generate voice-over for all scenes", type="primary"):
            try:
                pipeline().generate_voice(tts_name, progress_ui(), gender=gender, speed=speed)
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.error(str(exc))
        for i, scene in enumerate(project.scenes):
            if scene.audio_path and Path(scene.audio_path).exists():
                st.markdown(f"**Scene {i + 1}** · {scene.audio_duration:.1f}s — {scene.narration}")
                st.audio(scene.audio_path)

# ---------------------------------------------------------------- 4. subtitles
with tab_subs:
    project = current_project()
    if not project:
        st.info("Create or open a project first.")
    else:
        if not any(s.audio_duration for s in project.scenes):
            st.warning("No voice-over yet: timings will use the duration hints.")
        c1, c2 = st.columns(2)
        max_chars = c1.slider("Max letters per line", 16, 45, 22 if project.aspect == "9:16" else 36)
        max_lines = c2.slider("Lines per subtitle", 1, 3, 2)
        if st.button("📝 Generate subtitles", type="primary"):
            pipeline().generate_subtitles(max_chars, max_lines)
            st.rerun()
        if project.srt_path and Path(project.srt_path).exists():
            st.code(Path(project.srt_path).read_text(encoding="utf-8-sig"), language=None)
            file_download("⬇ Download .srt", project.srt_path, "application/x-subrip", "dl_srt")
            file_download("⬇ Download .ass", project.ass_path, "text/plain", "dl_ass")

# ---------------------------------------------------------------- 5. render
with tab_render:
    project = current_project()
    if not project:
        st.info("Create or open a project first.")
    elif not ffmpeg_available():
        st.error("FFmpeg is not installed — see README.")
    else:
        missing = [i + 1 for i, s in enumerate(project.scenes) if not (s.clip_path and Path(s.clip_path).exists())]
        if missing:
            st.warning(f"Scenes without a clip (a dark frame will be used): {missing}")
        burn = st.checkbox("Burn subtitles into the video", value=True)
        music = st.file_uploader("Background music (optional)", type=["mp3", "wav", "m4a", "aac"])
        if music is not None:
            dest = store.path(project, "uploads", "music" + Path(music.name).suffix.lower())
            dest.write_bytes(music.getvalue())
            project.background_music_path = str(dest)
        project.music_volume = st.slider("Music volume", 0.0, 0.6, float(project.music_volume), 0.05,
                                         help="Music is automatically lowered while the narration plays.")

        with st.expander("🏷 Logo / watermark", expanded=bool(project.logo_path)):
            st.caption("A transparent PNG looks best. The logo appears on every frame, "
                       "under the subtitles.")
            upload_key = f"logo_up_{project.project_id}_{st.session_state.get('logo_resets', 0)}"
            logo_file = st.file_uploader("Logo image", type=list(LOGO_EXTENSIONS), key=upload_key)
            if logo_file is not None:
                dest = store.path(project, "uploads", "logo" + Path(logo_file.name).suffix.lower())
                dest.write_bytes(logo_file.getvalue())
                project.logo_path = str(dest)
            if project.logo_path and Path(project.logo_path).exists():
                c1, c2, c3 = st.columns(3)
                project.logo_position = c1.selectbox(
                    "Position", LOGO_POSITIONS, index=LOGO_POSITIONS.index(project.logo_position)
                    if project.logo_position in LOGO_POSITIONS else 0,
                    format_func=lambda p: p.replace("-", " ").title())
                project.logo_size = c2.slider("Size (% of width)", 5, 35, round(project.logo_size * 100)) / 100
                project.logo_opacity = c3.slider("Opacity (%)", 10, 100, round(project.logo_opacity * 100)) / 100
                if project.aspect == "9:16" and project.logo_position.startswith("bottom"):
                    st.info("On Reels/Shorts the bottom corners are often covered by the app's buttons "
                            "and captions. A top corner is safer.")
                b1, b2 = st.columns(2)
                if b1.button("👁 Preview logo"):
                    store.save(project)
                    try:
                        st.session_state["logo_preview"] = str(pipeline().preview_logo())
                    except Exception as exc:  # noqa: BLE001
                        st.error(str(exc))
                if b2.button("🗑 Remove logo"):
                    project.logo_path = None
                    st.session_state["logo_resets"] = st.session_state.get("logo_resets", 0) + 1
                    st.session_state.pop("logo_preview", None)
                    store.save(project)
                    st.rerun()
                preview = st.session_state.get("logo_preview")
                if preview and Path(preview).exists():
                    st.image(preview, width=280 if project.aspect == "9:16" else 480)
            store.save(project)
        if st.button("🎬 Render final video", type="primary"):
            try:
                pipeline().render(burn_subtitles=burn, progress=progress_ui())
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.error(str(exc))
        if project.final_video_path and Path(project.final_video_path).exists():
            st.video(project.final_video_path)
            file_download("⬇ Download MP4", project.final_video_path, "video/mp4", "dl_mp4")
            st.text_area("Caption to post", project.description + "\n\n" + " ".join(project.hashtags))
