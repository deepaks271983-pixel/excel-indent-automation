"""Malayalam video script generation with the Claude API (structured output)."""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from config import Settings
from core.models import Scene, ScriptRequest, VideoProject
from utils.malayalam_text import is_malayalam, normalize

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


def generate_script(req: ScriptRequest, settings: Settings, client=None) -> VideoProject:
    """Call Claude and return a new VideoProject with editable scenes."""
    if not req.topic.strip():
        raise ScriptGenerationError("Please enter a topic.")

    if client is None:
        api_key = settings.anthropic_api_key
        if not api_key:
            raise ScriptGenerationError(
                "ANTHROPIC_API_KEY is not set. Add it to your environment or .streamlit/secrets.toml."
            )
        import anthropic

        client = anthropic.Anthropic(api_key=api_key)

    import anthropic

    try:
        # Server-side fallback: if the model declines, the API re-runs the request
        # on a fallback model inside the same call.
        response = client.beta.messages.parse(
            model=settings.claude_model,
            max_tokens=16000,
            system=SYSTEM_PROMPT.format(aspect=settings.aspect),
            messages=[{"role": "user", "content": _build_user_prompt(req)}],
            output_config={"effort": settings.claude_effort},
            output_format=GeneratedScript,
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
        raise ScriptGenerationError("Claude declined this topic. Try rephrasing it.")
    if response.stop_reason == "max_tokens":
        raise ScriptGenerationError("The script was cut off. Try fewer scenes or a shorter length.")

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
