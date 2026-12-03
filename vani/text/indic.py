"""Module 2.1: verse text for recitation (Devanagari and Tamil). Pure Python, no AI.

    normalize(text)              NFC, one kind of danda, verse numbers removed
    split_segments(text, lang)   the pieces the voice speaks one at a time
    detect_script(text)          "deva" | "taml" | "latn" | "mixed" | "none"

A segment ends at a single danda (।, a half-verse: short breath), a double
danda (॥, a full verse: long breath) or a line break (short breath). Verse
numbers such as ॥१॥ or ||1|| are markers, not words, so they are never spoken.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

DANDA = "।"         # ।
DOUBLE_DANDA = "॥"  # ॥

End = Literal["danda", "double", "line"]

LANGS = {"sa": "Sanskrit", "hi": "Hindi", "ta": "Tamil"}
SCRIPT_OF_LANG = {"sa": "deva", "hi": "deva", "ta": "taml"}

_DEVA = (0x0900, 0x097F)
_DEVA_EXT = (0xA8E0, 0xA8FF)
_TAML = (0x0B80, 0x0BFF)

# Digits of any script (ASCII, Devanagari ०-९, Tamil ௦-௯) and the Tamil number signs.
_DIGITS = r"0-9०-९௦-௲"


@dataclass(frozen=True)
class Segment:
    text: str
    end: End

    @property
    def pause_kind(self) -> str:
        return "long" if self.end == "double" else "short"


def normalize(text: str) -> str:
    """Clean pasted verse text without changing what is spoken.

    - Unicode NFC (pasted text often mixes composed and decomposed forms).
    - ASCII "||" / "|" used as dandas become ॥ / ।; a doubled single danda becomes ॥.
    - Verse numbers next to dandas (॥१॥, ॥ 12 ॥, ||3||, । १ ।) are removed.
    - Zero-width joiners are kept (they change how conjuncts render), other
      invisible characters and repeated spaces are dropped.
    """
    t = unicodedata.normalize("NFC", text)
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"[  -​  ﻿]", " ", t)  # odd spaces; keeps ZWNJ/ZWJ (200c/200d)
    t = t.replace("||", DOUBLE_DANDA).replace("|", DANDA)
    t = t.replace(DANDA + DANDA, DOUBLE_DANDA)
    # Verse numbers: a number fenced by dandas, or right after a double danda.
    t = re.sub(rf"([{DANDA}{DOUBLE_DANDA}])\s*[{_DIGITS}]+\s*([{DANDA}{DOUBLE_DANDA}])", DOUBLE_DANDA, t)
    t = re.sub(rf"{DOUBLE_DANDA}\s*[{_DIGITS}]+\.?(?=\s|$)", DOUBLE_DANDA, t)
    t = re.sub(rf"{DOUBLE_DANDA}+", DOUBLE_DANDA, t)
    t = re.sub(r"[ \t]+", " ", t)
    lines = [ln.strip() for ln in t.split("\n")]
    out: list[str] = []
    for ln in lines:  # at most one blank line in a row
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip()


def split_segments(text: str, lang: str | None = None) -> list[Segment]:
    """Split verse text into spoken segments. lang is accepted for future
    language rules (Tamil has no dandas, so it splits on line breaks and on the
    full stop / comma-free end of each line)."""
    t = normalize(text)
    segs: list[Segment] = []
    buf = ""
    for ch in t + "\n":
        if ch in (DANDA, DOUBLE_DANDA, "\n"):
            piece = buf.strip(" ,;:-")
            buf = ""
            end: End = "double" if ch == DOUBLE_DANDA else "danda" if ch == DANDA else "line"
            if piece and _speakable(piece):
                segs.append(Segment(piece, end))
            elif segs and end == "double" and segs[-1].end != "double":
                # "...text ।\n॥" or a verse number line: upgrade the previous pause
                segs[-1] = Segment(segs[-1].text, "double")
            elif segs and not piece and ch == "\n" and segs[-1].end == "line":
                # a blank line between stanzas = a full-verse pause
                segs[-1] = Segment(segs[-1].text, "double")
        else:
            buf += ch
    if segs and segs[-1].end == "line":
        segs[-1] = Segment(segs[-1].text, "double")  # the end of the text is always a full stop
    return segs


def verses(segments: list[Segment]) -> list[Segment]:
    """Join half-lines into whole verses (up to each double danda), for voices that
    sound more natural speaking a full verse at once. Half-line breaks become
    commas, which Parler-TTS turns into short breaths."""
    out: list[Segment] = []
    buf: list[str] = []
    for seg in segments:
        buf.append(seg.text)
        if seg.end == "double":
            out.append(Segment(_join_halves(buf), "double"))
            buf = []
    if buf:
        out.append(Segment(_join_halves(buf), "double"))
    return out


def _join_halves(parts: list[str]) -> str:
    return ", ".join(p.rstrip(",;: ") if i == len(parts) - 1 else p.rstrip(",.;: ")
                     for i, p in enumerate(parts))


def _speakable(piece: str) -> bool:
    return any(unicodedata.category(c)[0] == "L" for c in piece)


def detect_script(text: str) -> str:
    counts = {"deva": 0, "taml": 0, "latn": 0}
    for c in text:
        o = ord(c)
        if _DEVA[0] <= o <= _DEVA[1] or _DEVA_EXT[0] <= o <= _DEVA_EXT[1]:
            if c not in (DANDA, DOUBLE_DANDA) and not ("०" <= c <= "९"):
                counts["deva"] += 1
        elif _TAML[0] <= o <= _TAML[1]:
            counts["taml"] += 1
        elif c.isascii() and c.isalpha():
            counts["latn"] += 1
    total = sum(counts.values())
    if total == 0:
        return "none"
    best = max(counts, key=counts.get)
    return best if counts[best] >= 0.9 * total else "mixed"


def check_language(text: str, lang: str) -> str | None:
    """A plain-English warning when the text's script does not suit the language, else None."""
    if lang not in LANGS:
        return f"Unknown language {lang!r}. Use one of: {', '.join(LANGS)}."
    script = detect_script(text)
    want = SCRIPT_OF_LANG[lang]
    if script == "none":
        return "There is no text to recite."
    if script != want:
        names = {"deva": "Devanagari", "taml": "Tamil", "latn": "Latin (English letters)", "mixed": "mixed scripts"}
        return (f"{LANGS[lang]} should be written in {names[want]}, but this text is in {names[script]}. "
                "The voice may skip or mispronounce words.")
    return None


def summary(segments: list[Segment]) -> str:
    """'4 half-lines, 2 verses' for the Mantras page."""
    halves = sum(1 for s in segments if s.end != "double")
    verses = sum(1 for s in segments if s.end == "double")
    parts = []
    if halves:
        parts.append(f"{halves} half-line{'s' if halves != 1 else ''}")
    parts.append(f"{verses} verse{'s' if verses != 1 else ''}")
    return ", ".join(parts)
