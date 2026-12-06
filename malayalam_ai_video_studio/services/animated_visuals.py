"""Free "animated text" visuals: motion-graphics clips made with FFmpeg + libass.

An alternative to Runway: no key, no credits. Each scene becomes a moving
colour gradient with an accent bar, its headline popping in (Malayalam is
shaped by libass, like the subtitles) and soft floating dots.
"""

from __future__ import annotations

import re
from pathlib import Path

from services.subtitle_generator import (_ass_escape, _cover_font_size, _cover_line_limit, _glyph_width,
                                         cover_title_lines)
from utils.ffmpeg_utils import run_ffmpeg
from utils.malayalam_text import split_sentences

ANIMATED_MODE = "animated"
TASK_ID = "animated"            # stored as the scene's task id, so the pipeline knows how a clip was made

# (gradient colour 1, gradient colour 2, accent) — dark enough for white text
PALETTES = [
    ("#1B1035", "#5A2A6E", "#F4B183"),
    ("#0B2A3A", "#17606F", "#7FE3D0"),
    ("#2A1508", "#7A3412", "#FFD07A"),
    ("#0E1E3F", "#2B4C9A", "#9EC5FF"),
    ("#12301B", "#2F6B3A", "#C8F08F"),
    ("#3A0D1F", "#7E2045", "#FFB3C7"),
]
MAX_HEADLINE_WORDS = 5


def headline_for(narration: str) -> str:
    """Default on-screen text: the first sentence, at most a few words."""
    sentences = split_sentences(narration or "")
    first = sentences[0] if sentences else (narration or "").strip()
    words = first.split()
    text = re.sub(r"[.,;:।\s]+$", "", " ".join(words[:MAX_HEADLINE_WORDS]))
    return text + ("…" if len(words) > MAX_HEADLINE_WORDS else "")


def _ass_colour(hex_rgb: str, alpha: str = "00") -> str:
    r, g, b = hex_rgb[1:3], hex_rgb[3:5], hex_rgb[5:7]
    return f"&H{alpha}{b}{g}{r}".upper()


def _t(seconds: float) -> str:
    cs = int(round(seconds * 100))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6_000)
    s, cs = divmod(cs, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def animated_ass(text: str, width: int, height: int, duration: float, index: int = 0,
                 font: str = "Noto Sans Malayalam") -> str:
    """ASS overlay for one scene: accent bar, popping headline, floating dots."""
    _, _, accent = PALETTES[index % len(PALETTES)]
    lines = cover_title_lines(text, width, height)
    size = _cover_font_size(width, height) * (0.9 if len(lines) > 2 else 1.0)
    # Leave room for the 6 % push-in, and shrink a line that is one very long word.
    room = _cover_line_limit(width, height) * 0.92
    longest = max((_glyph_width(line) for line in lines), default=0)
    if longest > room:
        size *= room / longest
    size = round(size)
    cx, cy = width // 2, round(height * (0.40 if height > width else 0.42))
    bar_w, bar_h = round(width * 0.22), max(8, round(height * 0.007))
    bar_y = cy - round(size * (len(lines) * 0.62 + 0.55))
    end = _t(duration)
    ms = int(duration * 1000)

    events = []
    # Soft floating dots (deterministic positions; drift upwards over the scene).
    for k in range(14):
        x = (k * 397 + index * 131) % width
        y0 = (k * 613 + index * 257) % height
        y1 = y0 - round(height * (0.05 + (k % 4) * 0.02))
        d = 6 + (k % 3) * 4
        events.append(f"Dialogue: 0,{_t(0)},{end},Shape,,0,0,0,,{{\\an7\\move({x},{y0},{x},{y1})"
                      f"\\blur3\\alpha&HB0&\\1c{_ass_colour(accent)}\\p1}}m 0 0 l {d} 0 l {d} {d} l 0 {d}{{\\p0}}")
    # Accent bar that grows from the centre.
    events.append(f"Dialogue: 1,{_t(0.1)},{end},Shape,,0,0,0,,{{\\an5\\pos({cx},{bar_y})\\fscx0"
                  f"\\t(0,450,\\fscx100)\\1c{_ass_colour(accent)}\\p1}}"
                  f"m 0 0 l {bar_w} 0 l {bar_w} {bar_h} l 0 {bar_h}{{\\p0}}")
    # Headline: fade + pop in, then a slow push-in for the rest of the scene.
    if lines:
        body = r"\N".join(_ass_escape(line) for line in lines)
        events.append(f"Dialogue: 2,{_t(0.15)},{end},Head,,0,0,0,,{{\\an5\\pos({cx},{cy})\\fad(250,300)"
                      f"\\fscx70\\fscy70\\t(0,380,\\fscx100\\fscy100)\\t(380,{ms},\\fscx106\\fscy106)}}{body}")

    outline = max(2, size // 20)
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Head,{font},{size},&H00FFFFFF,&H000000FF,&H50000000,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},{outline * 2},5,0,0,0,1
Style: Shape,{font},20,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(events) + "\n"


def make_animated_clip(text: str, out_path: Path, duration: float, width: int, height: int, fps: int,
                       index: int = 0, font: str = "Noto Sans Malayalam",
                       fonts_dir: Path | None = None) -> Path:
    """Render one animated scene clip (no audio) of ``duration`` seconds."""
    from services.video_editor import _fonts_dir_arg

    c0, c1, _ = PALETTES[index % len(PALETTES)]
    out_path = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ass = out_path.with_suffix(".ass")
    ass.write_text(animated_ass(text, width, height, duration, index, font), encoding="utf-8")
    src = (f"gradients=s={width}x{height}:c0=0x{c0[1:]}:c1=0x{c1[1:]}:x0=0:y0=0:x1={width}:y1={height}"
           f":speed=0.012:duration={duration:.3f}:rate={fps}:seed={index + 1}")
    vf = f"vignette=PI/5,ass={ass.name}{_fonts_dir_arg(fonts_dir, ass.parent)},format=yuv420p"
    run_ffmpeg(["-f", "lavfi", "-i", src, "-vf", vf, "-t", f"{duration:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-an", str(out_path)],
               cwd=ass.parent)
    return out_path
