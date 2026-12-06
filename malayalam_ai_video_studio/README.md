# 🎬 Malayalam AI Video Studio

A Streamlit app that turns a topic into a finished **Malayalam short video**:

1. **Script:** Claude writes a Malayalam script, split into scenes (narration + English visual prompt). Or **paste your own script**, and Claude only adds the visual prompts.
2. **Visuals:** Runway generates one AI video clip per scene, or choose free **🎨 Animated text** motion graphics (no Runway needed).
3. **Voice-over:** clear offline **Piper** voices (Meera / Arjun, free), gTTS (free), or Google Cloud / Azure Malayalam voices, with a **male or female** voice choice and **speaking speed**.
4. **Subtitles:** Malayalam `.srt` + styled `.ass`, timed to the voice-over.
5. **Edit:** FFmpeg fits each clip to its narration, joins the scenes, mixes in background music (lowered automatically under the voice), adds your **logo watermark**, burns in the subtitles and exports an MP4, plus a **cover image** (thumbnail) with the title.

Default output is **9:16 (1080×1920)** for Reels / Shorts; 16:9 and 1:1 are also available.

> This project is separate from the Excel/D365 tools in the rest of this repository and does not change them.

---

## 📁 Structure

```
malayalam_ai_video_studio/
├── app.py                       # Streamlit UI (6 tabs)
├── download_voices.py           # One-time download of the Piper voices
├── config.py                    # Settings; secrets only from env / st.secrets
├── core/
│   ├── models.py                # Scene, VideoProject, ScriptRequest, SubtitleCue
│   ├── project_store.py         # Saves projects to output/projects/<id>/project.json
│   └── pipeline.py              # Runs the steps: clips → voice → subtitles → render
├── services/
│   ├── setup_check.py           # "Check setup" button: free key/tool checks
│   ├── batch.py                 # Several videos in one run, ZIP + CSV summary
│   ├── script_generator.py      # Claude API, structured JSON output (Pydantic)
│   ├── runway_client.py         # Runway API: create task → poll → download (+ offline mock)
│   ├── animated_visuals.py      # Free motion-graphics clips (FFmpeg + libass)
│   ├── tts_engine.py            # Piper / gTTS / Google Cloud / Azure / silent providers
│   ├── subtitle_generator.py    # Cue timing, SRT and ASS writers
│   └── video_editor.py          # FFmpeg: fit, join, mix, burn subtitles, export
├── utils/
│   ├── malayalam_text.py        # NFC normalisation, sentence split, Malayalam-aware wrapping
│   ├── ffmpeg_utils.py          # Run ffmpeg/ffprobe, read durations
│   └── logging_setup.py         # Logging that masks anything resembling a key
├── assets/fonts/README.md       # How to get Noto Sans Malayalam
├── tests/test_studio.py         # Offline tests (no keys or network needed)
├── .streamlit/secrets.toml.example
├── .env.example
├── requirements.txt
└── README.md
```

Each project is stored in `output/projects/<project_id>/`, with these folders: `clips/`, `images/`, `audio/`, `subtitles/`, `render/final.mp4` and `uploads/`.

---

## ⚙️ Setup

### 1. Python packages

```bash
cd malayalam_ai_video_studio
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. FFmpeg and a Malayalam font

| OS | Command |
|---|---|
| Ubuntu / Debian | `sudo apt install ffmpeg fonts-noto-core` |
| macOS | `brew install ffmpeg`, then install *Noto Sans Malayalam* from Google Fonts |
| Windows | `winget install Gyan.FFmpeg`, then install *Noto Sans Malayalam* from Google Fonts |

FFmpeg must include **libass** (the standard builds above do). Without a Malayalam font, the burned-in subtitles show empty boxes. See [assets/fonts/README.md](assets/fonts/README.md).

### 2b. Clear offline Malayalam voices (recommended)

```bash
python download_voices.py
```

Downloads the free **Piper** voices **Meera** (female) and **Arjun** (male), about 290 MB once, into `assets/voices/` (git-ignored). After that, voice-over works without internet or keys, and the app picks *Piper* as the default engine.

### 3. API keys (never commit them)

Use **either** Streamlit secrets:

```bash
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # then edit
```

**or** environment variables (see `.env.example`):

```bash
export ANTHROPIC_API_KEY=...        # Claude (script)
export RUNWAYML_API_SECRET=...      # Runway (video)
```

| Key | Needed for | Where to get it |
|---|---|---|
| `ANTHROPIC_API_KEY` | Script generation | Claude Console → API keys |
| `RUNWAYML_API_SECRET` | AI video clips | Runway developer portal |
| `GOOGLE_APPLICATION_CREDENTIALS` | Google Cloud TTS (optional) | GCP service-account JSON |
| `AZURE_SPEECH_KEY` (+ `AZURE_SPEECH_REGION`) | Azure TTS (optional) | Azure Speech resource |

`.streamlit/secrets.toml`, `.env` and `output/` are git-ignored by [.gitignore](.gitignore). The app only shows ✅ or ❌ for each key, never the value.

### 4. Run

```bash
cd malayalam_ai_video_studio
streamlit run app.py
```

Run it from this folder so Streamlit finds `.streamlit/secrets.toml`.

### 5. Check your setup
Click **🩺 Check setup** in the sidebar. It tests everything in a few seconds, and nothing is generated or charged:

| Check | How |
|---|---|
| FFmpeg | installed, and includes libass for subtitles |
| Malayalam font | Noto Sans Malayalam installed, or font files in `assets/fonts/` |
| Claude | looks up the model with your key (no text generated) |
| Runway | reads your account's credit balance |
| gTTS | speaks one Malayalam word |
| Piper | voices downloaded, and a sherpa-onnx version that can read Malayalam |

Each line shows ✅ / ⚠️ / ❌ / ➖ (not set up) with how to fix it. **Copy results** gives a plain-text report you can paste when asking for help. It never contains your keys.

---

## 🧪 Try it without any keys

1. In the sidebar, keep **Mock video mode** on and pick **Silent placeholder** as the voice-over engine.
2. **Script** tab → **Load demo script (offline)**.
3. Go through tabs 2 → 5. You get a real MP4 with coloured placeholder clips and burned-in Malayalam subtitles.

gTTS is free and needs no key, but it does need internet access to Google.

---

## 🧠 How each step works

### Script (Claude)
- Model `claude-opus-5-5` by default (`CLAUDE_MODEL` / `CLAUDE_EFFORT` to change it).
- Uses **structured outputs** (`client.beta.messages.parse` with a Pydantic schema), so every response arrives as valid JSON: title, description, hashtags, and scenes with `narration`, `visual_prompt` and `duration_seconds`.
- Turns on Anthropic's server-side refusal fallback (`fallbacks="default"`). If the model declines a request, the API retries it on a fallback model in the same call.
- The system prompt asks for natural spoken Malayalam in Malayalam script (not Manglish). Visual prompts are in English with no on-screen text.
- Every scene can be edited, added or removed in the UI before you spend video credits.

### Using your own script
Choose **✍ Use my own script** in the *Script* tab and paste your Malayalam narration.

- **One scene per paragraph:** leave a blank line between scenes. Labels such as `രംഗം 1:` or `Scene 2 -` are removed automatically. A script with no blank lines is split automatically instead.
- **Split automatically:** sentences are grouped into scenes of about 5 seconds, never more than about 10.
- The app shows how many scenes and roughly how many seconds you'll get before you create the project.
- **Your words are never changed.** Claude only writes an English visual prompt for each scene, plus a Malayalam title, caption and hashtags. Without an API key, every scene gets a simple placeholder prompt that you can edit before generating clips.
- A title you type yourself is always used. Otherwise the app uses Claude's title, or the script's first few words.

### Visuals (Runway)
- **Keyframe image → video** (default): `POST /v1/text_to_image` creates a keyframe, then `POST /v1/image_to_video` animates it. If you upload a reference image for a scene, that image is used instead of a generated keyframe.
- **Text → video**: `POST /v1/text_to_video`.
- Tasks are polled at `GET /v1/tasks/{id}` until `SUCCEEDED` and then downloaded. Errors are reported per scene, so one failed scene doesn't stop the others.
- Model names, ratios, the API version and timeouts are all set in `config.py` and can be overridden with environment variables. **Check them against the current Runway API docs before your first paid run.** Runway changes models and allowed values over time.
- **Mock mode** makes placeholder clips with FFmpeg, or a slow zoom over your uploaded image. It costs no credits.

### 🎨 Animated text visuals (free)
Choose **Visuals → 🎨 Animated text** in the sidebar. This is the default when no Runway key is set.

- Each scene becomes a motion-graphics clip: a slowly moving colour gradient (6 palettes, one per scene), an accent bar that grows in, the scene's **headline** popping in with a slow push-in, and soft floating dots. It fades out at the end of the scene.
- The headline is the scene's **On-screen text** (Script tab). Leave it empty to use the first few words of the narration.
- The text is drawn with libass, so Malayalam letters join correctly, and long words are shrunk to stay inside the frame. Subtitles appear below it.
- It is made with FFmpeg on your computer: no API key, no credits, a few seconds per scene. The clips are remade at render time, so they always match the final voice-over length and your latest text.
- Works in batch mode too (no Runway clips are counted).

### Voice-over
Pick **👩 Female** or **👨 Male** and a **speaking speed** in the *Voice-over* tab. Both are saved with the project, and **▶ Preview voice** plays a short sample before you generate every scene.

| Engine | Female | Male |
|---|---|---|
| **Piper** (free, offline, clear) | Meera (`ml_IN-meera-medium`) | Arjun (`ml_IN-arjun-medium`) |
| Azure Speech | `ml-IN-SobhanaNeural` | `ml-IN-MidhunNeural` |
| Google Cloud TTS | `ml-IN-Wavenet-A` | `ml-IN-Wavenet-B` |
| gTTS (free, default) | its only Malayalam voice | the same voice with its pitch lowered by FFmpeg |

- **Piper** runs neural voices on your computer with `sherpa-onnx`. Run `python download_voices.py` once. Speed changes are made by the voice model itself, which sounds natural. Use `sherpa-onnx` 1.x (as in `requirements.txt`): version 2.x can't read Malayalam text. The voices come from the [sherpa-onnx tts-models release](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models); override the folder or voice names with `PIPER_MODELS_DIR`, `PIPER_VOICE_FEMALE` and `PIPER_VOICE_MALE`.
- gTTS has just one Malayalam voice, which is female. Its "male" option keeps the speed but sounds less natural than a real male voice, so use Azure or Google Cloud when the voice matters. Set `GTTS_MALE_PITCH` (default `0.80`; lower means deeper) to adjust it.
- Google Cloud and Azure are ready to use: install their package from `requirements.txt` and set the key. Voice names can be overridden with `GOOGLE_TTS_VOICE_FEMALE`/`_MALE` and `AZURE_TTS_VOICE_FEMALE`/`_MALE`.
- **Speaking speed:** 0.75× to 1.5× (1.0× is normal). Azure uses SSML `prosody rate`, Google Cloud uses `speaking_rate`, and gTTS is sped up or slowed down with FFmpeg `atempo`, which keeps the pitch. Scene lengths and subtitle timings follow the new audio length automatically.
- If you change the voice or speed after generating, the tab warns you that the existing voice-over used the old settings.
- Each scene lasts as long as its narration plus a short pause, so the visuals always match the voice.

### Subtitles
- Narration is split at sentences, then commas and dashes, then wrapped by words. Wrapping counts *visible* Malayalam letters, ignoring vowel signs, virama and ZWJ/ZWNJ, and never breaks inside a word.
- Each cue's time within a scene is proportional to its length.
- Output: `.srt` (UTF-8 with BOM, for YouTube and players) and `.ass` (styled, used for burning in).

### Edit & export (FFmpeg)
1. Each clip is scaled and cropped to the frame, then looped or trimmed to the scene length.
2. Scenes are joined without re-encoding.
3. Narration audio is padded and joined per scene.
4. The final pass adds the logo watermark (if any), burns in the subtitles with libass, mixes the voice with background music (which is lowered under the voice using a sidechain compressor), and encodes H.264 + AAC with `+faststart`.

### Logo / watermark
In **5 · Edit & Export → 🏷 Logo / watermark**, upload a PNG, JPG or WEBP logo. A transparent PNG looks best.

- **Position:** top right (default), top left, bottom right or bottom left, with a margin of 4% of the video width from the edges.
- **Size:** 5–35% of the video width (default 15%). The height follows the logo's own shape.
- **Opacity:** 10–100% (default 85%).
- **👁 Preview logo** shows one frame with the logo, so you can check it before rendering.
- The logo sits under the subtitles, so it never covers them. On 9:16 videos the app suggests a top corner, because Reels/Shorts cover the bottom corners with their own buttons.
- The logo and its settings are saved with the project. **🗑 Remove logo** takes it off.

### Cover image (thumbnail)
In **5 · Edit & Export → 🖼 Cover image**, make a JPG cover to upload as the Reels cover or YouTube thumbnail.

- Pick the **scene** and the **moment** in it for the background frame. A scene without a clip gets a dark background.
- The title (the project title by default) is drawn in big letters in a dark box, at the **top, centre or bottom**, in **yellow or white**. It is drawn with libass, the same as the subtitles, so Malayalam letters join correctly.
- Long titles wrap onto up to 4 lines, and a very long word is shrunk so it always stays inside the frame. Press Enter in the title box to choose the line breaks yourself.
- On 9:16 the bottom position stays clear of the Reels/Shorts buttons. Your logo is added too, unless you untick it.
- In batch mode every video gets a cover (it can be turned off), and the ZIP has `01_<title>.jpg` next to each video.

### Batch: several videos at once
In **6 · Batch**, paste up to 20 topics, one per line. Blank lines, `#` comments and duplicates are ignored.

- All videos share the settings in the tab (tone, length, scenes per video, voice, speed, subtitles, optional logo) and in the sidebar (format, voice engine, mock mode, Runway mode).
- Before you start, it shows how many videos and minutes you'll get, and how many **Runway clips** it will use. If real Runway credits would be spent, you must tick a confirmation box first.
- Videos are made one after another. If one topic fails (for example, Claude declines it), the error is recorded and the batch carries on.
- **Results:** a table with each video's status, a player and download button per video, **Download all (ZIP)** (files named `01_<title>.mp4` and so on), and a **summary CSV**. Every video is also saved as a normal project that you can open and edit.
- *Demo script for every topic* runs the whole batch offline, with no Claude key, for testing.

---

## ✅ Tests

```bash
cd malayalam_ai_video_studio
python -m unittest discover -s tests -v
```

The tests run offline. They use a fake Claude client and a mocked Runway HTTP session. If FFmpeg is installed, one test also does a full end-to-end render in mock mode.

---

## 🔐 Security notes

- No keys in code, project JSON files or logs. The log filter masks anything that looks like a key or a bearer token.
- The Runway API key is only sent to the Runway API. Downloads from Runway's pre-signed output URLs are made without it.
- Uploaded images and music stay in the local project folder.
