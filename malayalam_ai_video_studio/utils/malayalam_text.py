"""Malayalam-aware text helpers: normalisation, sentence split, line wrapping.

Malayalam letters are built from several Unicode code points (consonant +
vowel sign + virama, ZWJ/ZWNJ for chillu forms), so ``len()`` overstates the
on-screen width. ``visible_length`` counts only base characters.
"""

from __future__ import annotations

import re
import unicodedata

ZWJ, ZWNJ = "‍", "‌"
_SENTENCE_END = re.compile(r"(?<=[.!?।॥])\s+|\n+")
_SOFT_BREAK = re.compile(r"(?<=[,;:—–])\s+")


def normalize(text: str) -> str:
    """NFC-normalise and collapse whitespace (keeps ZWJ/ZWNJ, they matter)."""
    text = unicodedata.normalize("NFC", text or "")
    text = text.replace("\r\n", "\n").replace("\t", " ")
    text = re.sub(r"[  ]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def is_malayalam(text: str, threshold: float = 0.5) -> bool:
    """True when at least ``threshold`` of the letters are Malayalam script."""
    letters = [c for c in text if c.isalpha() or unicodedata.category(c).startswith("M")]
    if not letters:
        return False
    ml = sum(1 for c in letters if "ഀ" <= c <= "ൿ")
    return ml / len(letters) >= threshold


def visible_length(text: str) -> int:
    """Approximate rendered width: ignore combining marks and joiners."""
    return sum(
        1 for c in text
        if c not in (ZWJ, ZWNJ) and not unicodedata.category(c).startswith("M")
    )


def split_sentences(text: str) -> list[str]:
    text = normalize(text)
    return [s.strip() for s in _SENTENCE_END.split(text) if s and s.strip()]


def wrap_words(text: str, max_chars: int) -> list[str]:
    """Greedy word wrap using ``visible_length``. Never splits inside a word."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and visible_length(candidate) > max_chars:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def chunk_for_subtitles(text: str, max_chars: int = 28, max_lines: int = 2) -> list[str]:
    """Split narration into subtitle cues of at most ``max_lines`` lines.

    Sentences are kept together where possible; long sentences are first
    broken at commas/dashes, then by word wrap. Lines in a cue are joined
    with ``\\n``.
    """
    cues: list[str] = []
    for sentence in split_sentences(text):
        for part in _SOFT_BREAK.split(sentence):
            part = part.strip()
            if not part:
                continue
            lines = wrap_words(part, max_chars)
            for i in range(0, len(lines), max_lines):
                cues.append("\n".join(lines[i:i + max_lines]))
    return cues


def estimate_speech_seconds(text: str, chars_per_second: float = 11.0) -> float:
    """Rough narration length, used before real audio exists."""
    return max(1.5, visible_length(normalize(text)) / chars_per_second)
