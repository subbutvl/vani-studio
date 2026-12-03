"""Module 4.6: the warning scanner. Finds what a voice would read wrongly, before conversion.

    scan(text, lang, kept=()) -> list[TextWarning]     sorted by position

Kinds: number (still in figures), roman (IV, Chapter X), mixed_script (words in another
script), legacy_tamil (Tamil typed in an old font, such as Bamini), long_sentence (over
MAX_SENTENCE characters), symbol (URLs, e-mail addresses and signs a voice cannot read) and
no_text (a page that needs OCR). Each warning has a key; a warning the user chose to keep
(Keep as is) has its key in `kept` and is not shown again. A key "kind:*:text" keeps that
text everywhere in the chapter.
"""

from __future__ import annotations

import bisect
import hashlib
import re
import unicodedata
from dataclasses import dataclass

from vani.text import legacy_tamil, numbers

MAX_SENTENCE = 250
KINDS = ("number", "roman", "mixed_script", "legacy_tamil", "long_sentence", "symbol", "no_text")
LABELS = {"number": "Number", "roman": "Roman numeral", "mixed_script": "Other script",
          "legacy_tamil": "Old Tamil font", "long_sentence": "Long sentence", "symbol": "Symbol",
          "no_text": "No text"}
_LANG_NAMES = {"en": "English", "ta": "Tamil", "hi": "Hindi", "sa": "Sanskrit"}


@dataclass(frozen=True)
class TextWarning:
    kind: str
    start: int
    end: int
    text: str
    message: str
    fix: str | None = None   # a safe replacement, when there is one ("Fix" in the editor)
    key: str = ""

    @property
    def keep_all_key(self) -> str:
        return f"{self.kind}:*:{self.text}"


# ---------------------------------------------------------------- sentences
_ABBREV = re.compile(r"(?:^|(?<=[\s(“\"']))(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|Prof|Rev|Capt|Col|Gen|Lt|Sgt|Mt|"
                     r"No|Vol|vs|etc|viz|cf|[A-Za-z]|[A-Za-z]\.[A-Za-z])\.$")
_SENTENCE = re.compile(r"[^\n.!?।॥]*(?:[.!?।॥]+[\"'”’)\]]*|\n|$)")


def sentences(text: str) -> list[tuple[int, int]]:
    """(start, end) of each sentence; a line break ends one too (verse, headings)."""
    out = []
    for m in _SENTENCE.finditer(text):
        s, e = m.start(), m.end()
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if e > s:
            if out and "\n" not in text[out[-1][1]:s] and _ABBREV.search(text, max(0, out[-1][1] - 12), out[-1][1]):
                out[-1] = (out[-1][0], e)  # "Mr. Darcy": one sentence
            else:
                out.append((s, e))
    return out


class Spans:
    """A set of (start, end) spans; `pos in spans` is a binary search."""

    def __init__(self, spans=()) -> None:
        merged: list[list[int]] = []
        for a, b in sorted(spans):
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        self.starts = [a for a, _b in merged]
        self.ends = [b for _a, b in merged]

    def __contains__(self, pos: int) -> bool:
        i = bisect.bisect_right(self.starts, pos) - 1
        return i >= 0 and pos < self.ends[i]


class _Keys:
    def __init__(self, text: str) -> None:
        self.text = text
        self.spans = sentences(text)
        self.starts = [s for s, _e in self.spans]

    def sentence(self, pos: int) -> tuple[int, int]:
        i = bisect.bisect_right(self.starts, pos) - 1
        if i >= 0 and self.spans[i][0] <= pos < max(self.spans[i][1], self.spans[i][0] + 1):
            return self.spans[i]
        return pos, pos

    def key(self, kind: str, start: int, piece: str) -> str:
        s, e = self.sentence(start)
        h = hashlib.sha1(self.text[s:e].encode("utf-8")).hexdigest()[:10]
        return f"{kind}:{h}:{piece}"


# ---------------------------------------------------------------- numbers
_EDGE = "\"'()[]{}“”‘’«»,;:!?.…—–-।॥*"
_DIGIT = re.compile(rf"[{numbers.DIGITS}]")
_TOKEN = re.compile(r"\S+")


def _number_warnings(text: str, lang: str) -> list[tuple[int, int, str, str | None]]:
    readable = {(m.start, m.end): m.words for m in numbers.find_numbers(text, lang)}
    out = []
    for m in _TOKEN.finditer(text):
        tok = m.group()
        if not _DIGIT.search(tok):
            continue
        s, e = m.start(), m.end()
        while s < e and text[s] in _EDGE:
            s += 1
        while e > s and text[e - 1] in _EDGE:
            e -= 1
        piece = text[s:e]
        if not _DIGIT.search(piece):
            continue
        fix = readable.get((s, e))
        if fix:
            msg = "A number in figures. Write it in words, or press Fix."
        elif re.search(rf"[{numbers.DIGITS}][-–][{numbers.DIGITS}]", piece):
            msg = "A range: write how it should be read, such as “nineteen ninety to ninety-five”."
        elif ":" in piece:
            msg = "A time or a verse reference: write how it should be read."
        elif re.search(rf"[{numbers.DIGITS}][./][{numbers.DIGITS}]", piece):
            msg = "A reference, date or fraction: write how it should be read."
        elif re.match(rf"0[{numbers.DIGITS}]", numbers._plain(piece)):
            msg = "A number with a leading zero: write it as it should be said."
        elif re.fullmatch(rf"[{numbers.DIGITS},]+", piece) and len(piece.replace(",", "")) > 12:
            msg = "A long string of digits (a phone or ISBN number?): write it as it should be said."
        else:
            msg = "A number joined to letters or signs: write how it should be read."
        out.append((s, e, msg, fix))
    return out


# ---------------------------------------------------------------- roman numerals
_ROMAN = re.compile(r"\b(?=[MDCLXVI])M{0,4}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})\b")
_ROMAN_AFTER = re.compile(r"(?i:Chapter|Part|Book|Volume|Vol\.|Section|Act|Scene|Canto|Appendix|Class)\s+$")
_ROMAN_RULER = re.compile(r"(?:Henry|George|Edward|Louis|Charles|William|Elizabeth|James|Richard|Pope|"
                          r"Pius|John|Paul|Leo|Gregory)\s+$")
_NOT_ROMAN = {"MIX", "DC", "CD", "MD", "CV", "MC", "CC", "CL", "DL", "LI", "MI", "DI", "MM", "XL", "XXX", "DIV"}
_ROMAN_VAL = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def roman_value(s: str) -> int:
    total = 0
    for i, c in enumerate(s):
        v = _ROMAN_VAL[c]
        total += -v if i + 1 < len(s) and _ROMAN_VAL[s[i + 1]] > v else v
    return total


def _roman_warnings(text: str, lang: str) -> list[tuple[int, int, str, str | None]]:
    out = []
    for m in _ROMAN.finditer(text):
        r = m.group()
        if not r:
            continue
        before = text[max(0, m.start() - 20):m.start()]
        after = text[m.end():m.end() + 1]
        if after in "'’" and text[m.end() + 1:m.end() + 2].isalpha():
            continue  # I'm, I'll
        single = len(r) == 1
        if single and not (_ROMAN_AFTER.search(before) or _ROMAN_RULER.search(before)):
            continue  # "I", "a V shape"
        if r in _NOT_ROMAN and not (_ROMAN_AFTER.search(before) or _ROMAN_RULER.search(before)):
            continue
        n = roman_value(r)
        words = numbers.to_words(str(n), lang)
        if lang == "en" and _ROMAN_RULER.search(before):
            words = "the " + numbers.to_words(str(n), "en", "th")  # Henry VIII: Henry the eighth
        out.append((m.start(), m.end(), f"A Roman numeral ({n}). Write it in words, such as “{words}”.", words))
    return out


# ---------------------------------------------------------------- scripts
_SCRIPT_RUN = {
    "latin": r"[A-Za-zÀ-ÖØ-öø-ÿ]+",
    "tamil": r"[஀-௿]+",
    "devanagari": r"[ऀ-ॿ]+",
}
_HOME = {"en": "latin", "ta": "tamil", "hi": "devanagari", "sa": "devanagari"}
_SCRIPT_NAMES = {"latin": "English (Latin) letters", "tamil": "Tamil letters", "devanagari": "Devanagari letters"}


def _runs(text: str, script: str):
    w = _SCRIPT_RUN[script]
    return re.finditer(rf"{w}(?:[ \-'’.]+{w})*", text)


def _script_warnings(text: str, lang: str, skip: list[tuple[int, int]]):
    home = _HOME.get(lang)
    if home is None:
        return []
    # A book in English with no other script needs no scan; a Tamil book with a little English
    # (a name, an abbreviation) does: the Tamil voice spells or garbles Latin letters.
    out = []
    for script in _SCRIPT_RUN:
        if script == home:
            continue
        for m in _runs(text, script):
            s, e = m.start(), m.end()
            if s in skip:
                continue
            piece = text[s:e].strip(" .-'’")
            if not piece:
                continue
            e = s + len(text[s:e].rstrip(" .-'’"))
            out.append((s, e, f"{_SCRIPT_NAMES[script]} in a {_LANG_NAMES.get(lang, lang)} chapter: the voice "
                              f"may misread them. Write them in {_LANG_NAMES.get(lang, lang)} letters.", None))
    return out


_PARA = re.compile(r"[^\n]+(?:\n[^\n]+)*")


def _legacy_warnings(text: str, lang: str):
    if lang != "ta":
        return []
    out = []
    for m in _PARA.finditer(text):
        para = m.group()
        if _NO_TEXT.fullmatch(para.strip()) or not legacy_tamil.candidates(_NO_TEXT.sub(" ", para)):
            continue
        try:
            fix, enc = legacy_tamil.convert(para)
        except ValueError:
            continue
        out.append((m.start(), m.end(), f"Tamil typed in an old font ({enc}). Press Fix to change it to "
                                        "Unicode Tamil, then check it.", fix))
    return out


# ---------------------------------------------------------------- symbols and pages
_URL = re.compile(r"\b(?:https?://|www\.)[^\s<>\"]+[^\s<>\".,;:!?)\]]")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_OK_PUNCT = set(".,;:!?'\"()[]-–—…‘’“”«»।॥ \n\t")
_SIGN_WORDS = {"&": "and", "%": "percent", "+": "plus", "=": "equals", "@": "at", "°": "degrees", "×": "times"}
_NO_TEXT = re.compile(r"\[Page (\d+) needs OCR\]")


def _symbol_warnings(text: str, lang: str):
    out, covered = [], []
    mark = Spans(m.span() for m in _NO_TEXT.finditer(text))
    for rx, what in ((_URL, "A web address"), (_EMAIL, "An e-mail address")):
        before = Spans(covered)
        for m in rx.finditer(text):
            if m.start() in before:
                continue  # the e-mail address inside a web address
            covered.append((m.start(), m.end()))
            out.append((m.start(), m.end(), f"{what}: write how it should be said, or remove it.", None))
    covered_spans = Spans(covered)
    for m in re.finditer(r"[^\w\s]+", text):
        s = m.start()
        if s in covered_spans or s in mark:
            continue
        piece = m.group()
        s += len(piece) - len(piece.lstrip("".join(_OK_PUNCT)))
        piece = piece.strip("".join(_OK_PUNCT))
        if not piece:
            continue
        odd = [c for c in piece if c not in _OK_PUNCT and unicodedata.category(c)[0] in "SP"
               and unicodedata.category(c) not in ("Mn", "Mc")]
        if not odd:
            continue
        fix = None
        if len(piece) == 1 and lang == "en" and piece in _SIGN_WORDS:
            fix = _SIGN_WORDS[piece]
        out.append((s, s + len(piece), "A sign the voice cannot read. Write it in words or remove it.", fix))
    return out


def _no_text_warnings(text: str):
    return [(m.start(), m.end(), f"Page {m.group(1)} has no readable text (a scan or an old font). "
                                 "Type it in, or run OCR when the app has it.", None)
            for m in _NO_TEXT.finditer(text)]


def _long_sentences(text: str, spans):
    out = []
    for s, e in spans:
        if e - s > MAX_SENTENCE:
            out.append((s, e, f"A sentence of {e - s} characters: a voice reads it in one breath and "
                              "may lose its way. Split it into shorter sentences.", None))
    return out


def scan(text: str, lang: str, kept=()) -> list[TextWarning]:
    kept = set(kept)
    keys = _Keys(text)
    found: list[tuple[str, tuple]] = []
    no_text = _no_text_warnings(text)
    legacy = _legacy_warnings(text, lang)
    symbols = _symbol_warnings(text, lang)
    blocked = [(s, e) for s, e, *_ in no_text + legacy]
    blocked += [(s, e) for s, e, msg, _f in symbols if msg.startswith(("A web", "An e-mail"))]
    found += [("no_text", w) for w in no_text]
    found += [("legacy_tamil", w) for w in legacy]
    blocked_spans = Spans(blocked)
    inside = lambda w: w[0] in blocked_spans  # noqa: E731
    found += [("number", w) for w in _number_warnings(text, lang) if not inside(w)]
    found += [("roman", w) for w in _roman_warnings(text, lang) if not inside(w)]
    found += [("mixed_script", w) for w in _script_warnings(text, lang, blocked_spans)]
    found += [("symbol", w) for w in symbols if not inside(w) or w[2].startswith(("A web", "An e-mail"))]
    found += [("long_sentence", w) for w in _long_sentences(text, keys.spans) if not inside(w)]
    # A roman numeral is Latin letters too: report it once, as a roman numeral.
    romans = Spans((w[0], w[1]) for k, w in found if k == "roman")
    out = []
    for kind, (s, e, msg, fix) in found:
        if kind == "mixed_script" and s in romans:
            continue
        piece = text[s:e]
        key = keys.key(kind, s, piece if kind != "long_sentence" else "")
        w = TextWarning(kind, s, e, piece, msg, fix, key)
        if key in kept or w.keep_all_key in kept:
            continue
        out.append(w)
    out.sort(key=lambda w: (w.start, KINDS.index(w.kind)))
    return out


def counts(warnings) -> dict[str, int]:
    out: dict[str, int] = {}
    for w in warnings:
        out[w.kind] = out.get(w.kind, 0) + 1
    return out


def line_col(text: str, pos: int) -> tuple[int, int]:
    line = text.count("\n", 0, pos) + 1
    return line, pos - (text.rfind("\n", 0, pos) + 1) + 1


__all__ = ["KINDS", "LABELS", "MAX_SENTENCE", "Spans", "TextWarning", "counts", "line_col", "roman_value", "scan",
           "sentences"]
