"""Module 4.5: the auto-cleaner. Makes extracted book text ready to be read aloud.

    clean(text, lang, opts=CleanOptions()) -> CleanResult(text, changes)

It runs in a fixed order: Unicode normalize, unwrap hard-wrapped lines, numbers to words,
symbols to words, tidy spaces. Every change is recorded (rule, before, after, and where it is
in the cleaned text), so the editor can show what the cleaner did, and the raw text is kept,
so it can all be undone. What cannot be done safely (a range such as 1990-95, a URL, old-font
Tamil) is left alone for the warning scanner (Module 4.6) to flag.
"""

from __future__ import annotations

import bisect
import re
import unicodedata
from dataclasses import dataclass, field

from vani.text import numbers, scan

SENTENCE_END = ".!?।॥"

_WORDS = {
    "percent": {"en": "percent", "ta": "சதவீதம்", "hi": "प्रतिशत", "sa": "प्रतिशतम्"},
    "and": {"en": "and", "ta": "மற்றும்", "hi": "और", "sa": "च"},
    "rupees": {"en": "rupees", "ta": "ரூபாய்", "hi": "रुपये", "sa": "रूप्यकाणि"},
    "degrees": {"en": "degrees", "ta": "டிகிரி", "hi": "डिग्री", "sa": "अंशाः"},
}


@dataclass(frozen=True)
class CleanOptions:
    unwrap: bool = True
    numbers: bool = True
    symbols: bool = True
    spaces: bool = True


@dataclass(frozen=True)
class Change:
    start: int     # in the cleaned text
    end: int
    before: str
    after: str
    rule: str      # "normalize" | "unwrap" | "number" | "symbol" | "spaces"


@dataclass
class CleanResult:
    text: str
    changes: list[Change] = field(default_factory=list)

    def count(self, rule: str | None = None) -> int:
        return sum(1 for c in self.changes if rule is None or c.rule == rule)

    def summary(self) -> str:
        if not self.changes:
            return "The cleaner changed nothing."
        names = {"number": "numbers", "symbol": "symbols", "unwrap": "joined lines", "spaces": "spacing",
                 "normalize": "characters"}
        parts = [f"{self.count(r)} {names[r]}" for r in names if self.count(r)]
        return f"The cleaner made {len(self.changes)} changes: " + ", ".join(parts) + "."


class _Stage:
    """Applies one rule's replacements and moves the earlier changes to their new places."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.changes: list[Change] = []

    def apply(self, edits: list[tuple[int, int, str]], rule: str, record: bool = True) -> None:
        """edits: (start, end, replacement) in the current text, not overlapping."""
        edits = sorted(e for e in edits if self.text[e[0]:e[1]] != e[2])
        if not edits:
            return
        out, pos, shift, new_changes, spans = [], 0, 0, [], []
        for start, end, rep in edits:
            out.append(self.text[pos:start])
            spans.append((start, end, start + shift, start + shift + len(rep)))
            if record:
                new_changes.append(Change(start + shift, start + shift + len(rep), self.text[start:end], rep, rule))
            out.append(rep)
            shift += len(rep) - (end - start)
            pos = end
        out.append(self.text[pos:])

        ends = [e for _s, e, _ns, _ne in spans]

        def move(p: int) -> int:
            i = bisect.bisect_right(ends, p)       # spans[:i] end at or before p
            if i < len(spans) and spans[i][0] < p:  # inside a replaced piece: keep it inside the new one
                s, _e, ns, ne = spans[i]
                return min(ns + (p - s), ne)
            return p + (spans[i - 1][3] - spans[i - 1][1] if i else 0)

        kept = []
        for c in self.changes:
            s, e = move(c.start), move(c.end)
            kept.append(Change(s, max(s, e), c.before, c.after, c.rule))
        self.text = "".join(out)
        self.changes = sorted(kept + new_changes, key=lambda c: c.start)

    def sub(self, pattern: re.Pattern, repl, rule: str, record: bool = True, protect: bool = False) -> None:
        edits = []
        guarded = scan.Spans(_protected(self.text) if protect else ())
        for m in pattern.finditer(self.text):
            if m.start() in guarded:
                continue
            rep = repl(m) if callable(repl) else m.expand(repl)
            if rep is not None:
                edits.append((m.start(), m.end(), rep))
        self.apply(edits, rule, record)


_SCENE_BREAK = re.compile(r"(?m)^[ \t]*(?:[*~•·#=_\-–—]\s*){3,}$")
_BULLET = re.compile(r"(?m)^[ \t]*[•·▪●◦‣\-–—*][ \t]+")
_PERCENT = re.compile(rf"(?<=[{numbers.DIGITS}])\s?%")
_RUPEES = re.compile(rf"(?:₹|\bRs\.?|\bINR)\s?(?P<num>[{numbers.DIGITS}][{numbers.DIGITS},.]*)")
_DEGREES = re.compile(rf"(?<=[{numbers.DIGITS}])\s?°(?:\s?[CF]\b)?")
_AMP = re.compile(r"(?<=\s)&(?=\s)")
_EDGE_SPACE = re.compile(r"[ \t\u00a0]+(?=\n)|(?<=\n)[ \t\u00a0]+")
_MANY_SPACES = re.compile(r"[ \t\u00a0]{2,}|[\t\u00a0]")
_BLANKS = re.compile(r"\n{3,}")
_QUOTE_SPACE = re.compile(r" +([,.;:!?।॥])")


def _protected(text: str) -> list[tuple[int, int]]:
    """Spans the cleaner must not touch: [Page N needs OCR] marks, web and e-mail addresses."""
    return [(m.start(), m.end()) for rx in (scan._NO_TEXT, scan._URL, scan._EMAIL) for m in rx.finditer(text)]


def _unwrap_edits(text: str) -> list[tuple[int, int, str]]:
    """A single line break between two long lines, the first not ending a sentence, is a
    hard wrap: join with a space. Short lines (verse, the lines of a kural) stay as they are."""
    edits = []
    for m in re.finditer(r"(?<!\n)\n(?!\n)", text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        nxt_end = text.find("\n", m.end())
        prev, nxt = text[line_start:m.start()], text[m.end():nxt_end if nxt_end != -1 else len(text)]
        if len(prev) < 60 or prev.rstrip().endswith(tuple(SENTENCE_END)):
            continue
        if prev.endswith("-") and prev[-2:-1].isalpha() and prev[-2:-1].isascii() and nxt[:1].islower():
            edits.append((m.start() - 1, m.end(), ""))  # chil-\ndren -> children
        elif len(nxt) >= 20:
            edits.append((m.start(), m.end(), " "))
    return edits


def clean(text: str, lang: str, opts: CleanOptions = CleanOptions()) -> CleanResult:
    st = _Stage(text.replace("\r\n", "\n").replace("\r", "\n"))
    # 1. Unicode: one form for every letter (pasted text mixes composed and decomposed).
    nfc = unicodedata.normalize("NFC", st.text)
    if nfc != st.text:
        st.text = nfc  # positions of earlier changes: none yet
    st.sub(re.compile(r"[­​⁠﻿]"), "", "normalize", record=False)
    # 2. Lines.
    if opts.unwrap:
        st.apply(_unwrap_edits(st.text), "unwrap")
    st.sub(_SCENE_BREAK, "", "symbol")      # * * * between scenes: a pause, not words
    st.sub(_BULLET, "", "symbol")
    # 3. Symbols that sit with a number come first, so "₹500" becomes "five hundred rupees".
    if opts.symbols:
        def rupees(m: re.Match) -> str | None:
            w = numbers.to_words(m.group("num").rstrip(".,"), lang)
            tail = m.group("num")[len(m.group("num").rstrip(".,")):]
            return f"{w} {_WORDS['rupees'][lang]}{tail}" if w else None

        if lang in _WORDS["rupees"]:
            st.sub(_RUPEES, rupees, "symbol", protect=True)
            st.sub(_PERCENT, f" {_WORDS['percent'][lang]}", "symbol", protect=True)
            st.sub(_DEGREES, f" {_WORDS['degrees'][lang]}", "symbol", protect=True)
            st.sub(_AMP, _WORDS["and"][lang], "symbol", protect=True)
    # 4. Numbers.
    if opts.numbers and lang in numbers.LANGS:
        found = numbers.find_numbers(st.text, lang)
        guarded = scan.Spans(_protected(st.text))
        st.apply([(m.start, m.end, m.words) for m in found if m.words and m.start not in guarded], "number")
    # 5. Spaces.
    if opts.spaces:
        st.sub(_EDGE_SPACE, "", "spaces", record=False)
        st.sub(_MANY_SPACES, " ", "spaces", record=False)
        st.sub(_QUOTE_SPACE, r"\1", "spaces", record=False)
        st.sub(_BLANKS, "\n\n", "spaces", record=False)
    lead = len(st.text) - len(st.text.lstrip("\n "))
    trail = len(st.text.rstrip("\n "))
    st.apply([(0, lead, ""), (max(trail, lead), len(st.text), "")], "spaces", record=False)
    return CleanResult(st.text, [c for c in st.changes if c.end <= len(st.text)])


__all__ = ["Change", "CleanOptions", "CleanResult", "SENTENCE_END", "clean"]
