"""Build subtitle cues from scene narration + audio timings; write SRT and ASS."""

from __future__ import annotations

import unicodedata
from pathlib import Path

from core.models import Scene, SubtitleCue
from utils.malayalam_text import chunk_for_subtitles, visible_length


def build_cues(scenes: list[Scene], padding: float = 0.0,
               max_chars: int = 28, max_lines: int = 2) -> list[SubtitleCue]:
    """Spread each scene's narration over its audio time.

    Time inside a scene is shared between cues in proportion to their
    visible length, so longer lines stay on screen longer.
    """
    cues: list[SubtitleCue] = []
    offset = 0.0
    for scene in scenes:
        speech = float(scene.audio_duration or scene.duration_hint)
        chunks = chunk_for_subtitles(scene.narration, max_chars=max_chars, max_lines=max_lines)
        weights = [max(1, visible_length(c)) for c in chunks]
        total = sum(weights) or 1
        t = offset
        for chunk, weight in zip(chunks, weights):
            length = speech * weight / total
            cues.append(SubtitleCue(start=round(t, 3), end=round(t + length, 3), text=chunk))
            t += length
        offset += speech + padding
    return cues


def _srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _ass_time(seconds: float) -> str:
    cs = int(round(seconds * 100))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6_000)
    s, cs = divmod(cs, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def to_srt(cues: list[SubtitleCue]) -> str:
    blocks = [f"{i}\n{_srt_time(c.start)} --> {_srt_time(c.end)}\n{c.text}\n"
              for i, c in enumerate(cues, start=1)]
    return "\n".join(blocks)


def to_ass(cues: list[SubtitleCue], width: int, height: int, font: str = "Noto Sans Malayalam") -> str:
    font_size = round(min(width * 0.056, height * 0.055))
    margin_v = round(height * (0.16 if height > width else 0.08))
    outline = max(2, font_size // 14)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{font_size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},1,2,{round(width * 0.06)},{round(width * 0.06)},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for c in cues:
        text = c.text.replace("{", "(").replace("}", ")").replace("\n", r"\N")
        events.append(f"Dialogue: 0,{_ass_time(c.start)},{_ass_time(c.end)},Default,,0,0,0,,{text}")
    return header + "\n".join(events) + "\n"


COVER_POSITIONS = ("top", "center", "bottom")
COVER_COLOURS = {"yellow": "&H0000E5FF", "white": "&H00FFFFFF"}   # ASS colours are &HAABBGGRR
_ALIGNMENT = {"top": 8, "center": 5, "bottom": 2}


def _ass_escape(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")")


def _glyph_width(text: str) -> int:
    """Rough on-screen width in letters: vowel signs such as ാ ി േ take space, virama and ZWJ don't."""
    return sum(1 for c in text if unicodedata.category(c) not in ("Mn", "Cf"))


def _cover_font_size(width: int, height: int) -> int:
    return round(min(width * 0.10, height * 0.11))


def _cover_line_limit(width: int, height: int) -> int:
    """Letters per line that fit inside the side margins and box padding (bold Malayalam ≈ 0.55 em)."""
    size = _cover_font_size(width, height)
    usable = width * 0.88 - 2 * max(8, size // 4)
    return max(6, int(usable / (size * 0.55)))


def cover_title_lines(title: str, width: int, height: int) -> list[str]:
    """Wrap the title into at most 4 lines that fit across the frame."""
    limit = _cover_line_limit(width, height)
    lines: list[str] = []
    for part in (title or "").strip().splitlines():
        current = ""
        for word in part.split():
            candidate = f"{current} {word}".strip()
            if current and _glyph_width(candidate) > limit:
                lines.append(current)
                current = word
            else:
                current = candidate
        if current:
            lines.append(current)
    return lines[:4]


def cover_ass(title: str, width: int, height: int, font: str = "Noto Sans Malayalam",
              position: str = "center", colour: str = "yellow") -> str:
    """ASS file that draws a big title in a dark box, used for the cover image."""
    if position not in COVER_POSITIONS:
        raise ValueError(f"Unknown cover position: {position}")
    lines = cover_title_lines(title, width, height)
    if not lines:
        raise ValueError("Type a title for the cover.")
    limit = _cover_line_limit(width, height)
    longest = max(_glyph_width(line) for line in lines)
    font_size = _cover_font_size(width, height)
    if longest > limit:                   # one very long word: shrink so it still fits
        font_size = round(font_size * limit / longest)
    pad = max(8, font_size // 4)
    margin_v = round(height * (0.18 if height > width else 0.10))  # clear of Reels/Shorts buttons
    text = r"\N".join(_ass_escape(line) for line in lines)
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cover,{font},{font_size},{COVER_COLOURS.get(colour, COVER_COLOURS["yellow"])},&H000000FF,&H40000000,&H40000000,-1,0,0,0,100,100,0,0,3,{pad},0,{_ALIGNMENT[position]},{round(width * 0.06)},{round(width * 0.06)},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:10:00.00,Cover,,0,0,0,,{text}
"""


def write_subtitles(cues: list[SubtitleCue], srt_path: Path, ass_path: Path,
                    width: int, height: int, font: str) -> tuple[Path, Path]:
    # UTF-8 with BOM for SRT helps some Windows players show Malayalam correctly.
    srt_path.write_text(to_srt(cues), encoding="utf-8-sig")
    ass_path.write_text(to_ass(cues, width, height, font), encoding="utf-8")
    return srt_path, ass_path
