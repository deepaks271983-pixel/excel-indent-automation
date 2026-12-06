"""Malayalam video script generation with the Claude API (structured output)."""

from __future__ import annotations

import logging
import re

from pydantic import BaseModel, Field

from config import Settings
from core.models import Scene, ScriptRequest, VideoProject
from utils.malayalam_text import estimate_speech_seconds, is_malayalam, normalize, split_sentences

log = logging.getLogger(__name__)

TONES = ["informative", "storytelling", "emotional", "funny", "inspirational",
         "devotional", "news / explainer", "promotional"]


class ScriptGenerationError(RuntimeError):
    pass


class ScriptScene(BaseModel):
    narration: str = Field(description="Voice-over for this scene, natural spoken Malayalam in Malayalam script.")
    visual_prompt: str = Field(description="English prompt for an AI video model describing what is on screen.")
    duration_seconds: int = Field(description="Suggested scene length in seconds (3-10).")


class GeneratedScript(BaseModel):
    title: str = Field(description="Catchy video title in Malayalam.")
    description: str = Field(description="Short post caption / description in Malayalam.")
    hashtags: list[str] = Field(description="5-10 relevant hashtags without spaces.")
    scenes: list[ScriptScene]


SYSTEM_PROMPT = """You are an experienced Malayalam scriptwriter for short social-media videos.

Write narration in natural, conversational Malayalam as spoken in Kerala, using Malayalam
script (never Manglish/transliteration). Keep sentences short so they work as voice-over
and as on-screen subtitles. English brand names or technical terms may stay in English
when that is how Malayalis say them.

For each scene also write a visual prompt in English for an AI text/image-to-video model:
describe subject, setting, camera movement, lighting and mood in one or two sentences.
Visual prompts must not ask for any written text, logos, subtitles or real people's
likenesses, and must suit a {aspect} vertical/horizontal frame as given.

Open with a strong hook in the first scene and end with a clear closing line or call to
action. Make the scene durations add up to roughly the requested total length; a
Malayalam narrator speaks about 10-12 Malayalam letters per second, so size each scene's
narration to fit its duration."""


def _build_user_prompt(req: ScriptRequest) -> str:
    lines = [
        f"Topic: {req.topic}",
        f"Tone: {req.tone}",
        f"Audience: {req.audience}",
        f"Platform: {req.platform}",
        f"Total length: about {req.target_seconds} seconds",
        f"Number of scenes: {req.num_scenes}",
    ]
    if req.extra_instructions.strip():
        lines.append(f"Extra instructions: {req.extra_instructions.strip()}")
    return "\n".join(lines)


def script_to_project(script: GeneratedScript, req: ScriptRequest, aspect: str) -> VideoProject:
    scenes = [
        Scene(
            index=i,
            narration=normalize(s.narration),
            visual_prompt=s.visual_prompt.strip(),
            duration_hint=float(min(max(s.duration_seconds, 3), 10)),
        )
        for i, s in enumerate(script.scenes)
    ]
    return VideoProject(
        title=normalize(script.title),
        topic=req.topic,
        aspect=aspect,
        description=normalize(script.description),
        hashtags=[h if h.startswith("#") else f"#{h}" for h in script.hashtags],
        scenes=scenes,
    )


def _make_client(settings: Settings):
    api_key = settings.anthropic_api_key
    if not api_key:
        raise ScriptGenerationError(
            "ANTHROPIC_API_KEY is not set. Add it to your environment or .streamlit/secrets.toml."
        )
    import anthropic

    return anthropic.Anthropic(api_key=api_key)


def _call_claude(settings: Settings, client, system: str, user: str, output_format,
                 refusal_hint: str, cutoff_hint: str):
    """One structured-output request with friendly errors. Returns the response."""
    import anthropic

    client = client or _make_client(settings)
    try:
        # Server-side fallback: if the model declines, the API re-runs the request
        # on a fallback model inside the same call.
        response = client.beta.messages.parse(
            model=settings.claude_model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": settings.claude_effort},
            output_format=output_format,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError as exc:
        raise ScriptGenerationError("Claude rejected the API key (authentication error).") from exc
    except anthropic.RateLimitError as exc:
        raise ScriptGenerationError("Claude rate limit reached. Please try again shortly.") from exc
    except anthropic.APIStatusError as exc:
        raise ScriptGenerationError(f"Claude API error ({exc.status_code}): {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise ScriptGenerationError("Could not reach the Claude API. Check your network.") from exc
    if response.stop_reason == "refusal":
        raise ScriptGenerationError(refusal_hint)
    if response.stop_reason == "max_tokens":
        raise ScriptGenerationError(cutoff_hint)
    return response


def generate_script(req: ScriptRequest, settings: Settings, client=None) -> VideoProject:
    """Call Claude and return a new VideoProject with editable scenes."""
    if not req.topic.strip():
        raise ScriptGenerationError("Please enter a topic.")

    response = _call_claude(
        settings, client, SYSTEM_PROMPT.format(aspect=settings.aspect), _build_user_prompt(req),
        GeneratedScript, refusal_hint="Claude declined this topic. Try rephrasing it.",
        cutoff_hint="The script was cut off. Try fewer scenes or a shorter length.",
    )

    script: GeneratedScript | None = response.parsed_output
    if script is None or not script.scenes:
        raise ScriptGenerationError("Claude returned no usable script. Please try again.")

    project = script_to_project(script, req, settings.aspect)
    if not all(is_malayalam(s.narration) for s in project.scenes):
        log.warning("Some scene narration is not mainly Malayalam script; please review it.")
    log.info("Generated script '%s' with %d scenes", project.title, len(project.scenes))
    return project


def demo_project(topic: str, aspect: str) -> VideoProject:
    """Offline sample script so the pipeline can be tried without an API key."""
    scenes = [
        ("മഴ പെയ്യുമ്പോൾ കേരളം ഒരു പച്ചപ്പരവതാനി പോലെ തിളങ്ങുന്നു.",
         "Aerial drone shot over lush green Kerala backwaters in heavy monsoon rain, slow forward motion, cinematic soft light"),
        ("തെങ്ങിൻതോപ്പുകളിലൂടെ കാറ്റ് വീശുമ്പോൾ മനസ്സിനും ഒരു കുളിർമ.",
         "Coconut palms swaying in monsoon wind, raindrops on leaves, low-angle tracking shot, moody grey sky"),
        ("ഒരു ചൂടുള്ള ചായയും കുറച്ച് പഴംപൊരിയും, മഴക്കാലത്തിന്റെ സ്വന്തം രുചി.",
         "Close-up of a steaming glass of tea and golden banana fritters on a wooden table, rain falling outside the window, warm light"),
        ("ഈ മഴക്കാലം നിങ്ങൾക്ക് എങ്ങനെയുണ്ട്? കമന്റിൽ പറയൂ!",
         "A colourful umbrella moving along a wet village road lined with greenery, gentle rain, slow dolly shot"),
    ]
    return VideoProject(
        title="കേരളത്തിലെ മഴക്കാലം",
        topic=topic or "Kerala monsoon (demo)",
        aspect=aspect,
        description="മഴക്കാലത്തിന്റെ ഭംഗി ഒരു മിനിറ്റിൽ. (ഡെമോ സ്ക്രിപ്റ്റ്)",
        hashtags=["#Kerala", "#Monsoon", "#Malayalam", "#Mazha"],
        scenes=[Scene(index=i, narration=n, visual_prompt=v, duration_hint=5.0)
                for i, (n, v) in enumerate(scenes)],
    )


# ---------------------------------------------------------------- own script
SPLIT_MODES = {"paragraphs": "One scene per paragraph (blank line between scenes)",
               "auto": "Split automatically (~5 seconds per scene)"}
PLACEHOLDER_PROMPT = ("Cinematic establishing shot of a green Kerala landscape, soft natural light, "
                      "slow camera movement")
_SCENE_LABEL = re.compile(r"^\s*(?:scene|രംഗം|സീൻ)\s*\d+\s*[:.)\-–]\s*", re.IGNORECASE)


class VisualPrompt(BaseModel):
    scene_number: int = Field(description="1-based scene number, matching the input.")
    visual_prompt: str = Field(description="English prompt for an AI video model for this scene.")


class OwnScriptVisuals(BaseModel):
    title: str = Field(description="Catchy title in Malayalam for the whole video.")
    description: str = Field(description="Short post caption in Malayalam.")
    hashtags: list[str] = Field(description="5-10 relevant hashtags without spaces.")
    prompts: list[VisualPrompt]


VISUALS_SYSTEM_PROMPT = """You are a video director preparing visuals for a Malayalam short video.
You receive the narration, already split into numbered scenes. Do NOT rewrite or translate the
narration. For each scene, write one English visual prompt for an AI text/image-to-video model:
subject, setting, camera movement, lighting and mood in one or two sentences, matching what that
scene says. Visual prompts must not ask for written text, logos, subtitles or real people's
likenesses, and must suit a {aspect} frame. Also give a Malayalam title, a short Malayalam caption
and hashtags for the whole video. Return exactly one prompt per scene, numbered like the input."""


def split_script_into_scenes(text: str, mode: str = "paragraphs",
                             target_seconds: float = 5.0, max_seconds: float = 10.0) -> list[str]:
    """Split a pasted script into scene narrations.

    "paragraphs": blank lines separate scenes (labels like "Scene 1:" are removed);
    a script without blank lines falls back to "auto".
    "auto": consecutive sentences are grouped until a scene reaches ~target_seconds.
    """
    text = normalize(text)
    if not text:
        return []
    if mode == "paragraphs":
        paragraphs = [_SCENE_LABEL.sub("", p).strip() for p in re.split(r"\n\s*\n", text)]
        paragraphs = [" ".join(p.split()) for p in paragraphs if p]
        if len(paragraphs) > 1:
            return paragraphs
    scenes, current = [], ""
    for sentence in split_sentences(_SCENE_LABEL.sub("", text)):
        sentence = _SCENE_LABEL.sub("", sentence)
        candidate = f"{current} {sentence}".strip()
        if current and estimate_speech_seconds(candidate) > max_seconds:
            scenes.append(current)
            current = sentence
        else:
            current = candidate
        if estimate_speech_seconds(current) >= target_seconds:
            scenes.append(current)
            current = ""
    if current:
        scenes.append(current)
    return scenes


def project_from_own_script(text: str, settings: Settings, title: str = "", mode: str = "paragraphs",
                            use_claude: bool = True, client=None) -> VideoProject:
    """Build a project from the user's own narration. Claude only adds visual prompts,
    title, caption and hashtags; the narration is kept exactly as written."""
    narrations = split_script_into_scenes(text, mode)
    if not narrations:
        raise ScriptGenerationError("Please paste your script first.")
    if len(narrations) > 40:
        raise ScriptGenerationError(f"That makes {len(narrations)} scenes; please keep it to 40 or fewer.")

    prompts = [PLACEHOLDER_PROMPT] * len(narrations)
    description, hashtags, ai_title = "", [], ""
    if use_claude:
        numbered = "\n\n".join(f"Scene {i}: {n}" for i, n in enumerate(narrations, start=1))
        response = _call_claude(
            settings, client, VISUALS_SYSTEM_PROMPT.format(aspect=settings.aspect),
            f"Video title (may be empty): {title}\n\n{numbered}", OwnScriptVisuals,
            refusal_hint="Claude declined to write visuals for this script.",
            cutoff_hint="The response was cut off. Try a shorter script.",
        )
        visuals: OwnScriptVisuals | None = response.parsed_output
        if visuals is None:
            raise ScriptGenerationError("Claude returned no usable visual prompts. Please try again.")
        for item in visuals.prompts:
            if 1 <= item.scene_number <= len(prompts) and item.visual_prompt.strip():
                prompts[item.scene_number - 1] = item.visual_prompt.strip()
        ai_title, description = normalize(visuals.title), normalize(visuals.description)
        hashtags = [h if h.startswith("#") else f"#{h}" for h in visuals.hashtags]

    scenes = [
        Scene(index=i, narration=n, visual_prompt=p,
              duration_hint=float(min(max(round(estimate_speech_seconds(n)), 3), 10)))
        for i, (n, p) in enumerate(zip(narrations, prompts))
    ]
    first_words = " ".join(narrations[0].split()[:5])
    return VideoProject(
        title=normalize(title) or ai_title or first_words,
        topic="(own script)",
        aspect=settings.aspect,
        description=description,
        hashtags=hashtags,
        scenes=scenes,
    )
