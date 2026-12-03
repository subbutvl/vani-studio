"""Module 4.3: numbers read as words, in English, Tamil, Hindi and Sanskrit.

    to_words(token, lang) -> str | None     "2,345" -> "two thousand three hundred and forty-five"
    expand(text, lang) -> (text, changes)    every number that can be read safely, in place
    find_numbers(text) -> list[NumberMatch]  where the numbers are (the scanner uses it too)

English uses num2words (LGPL); Tamil, Hindi and Sanskrit use AI4Bharat's indic-numtowords
(MIT), because num2words has none of them. Indian grouping (1,00,000), decimals, and Tamil
(௧௨) and Devanagari (१२) digits are read. to_words() returns None when a number cannot be
read the same way every time: ranges (1990-95), verse or section references (1.2.3), times
(10:30), leading zeros (007), very long digit strings (phone numbers) and numbers glued to
letters. Those are left for the scanner to flag.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

LANGS = ("en", "ta", "hi", "sa")
_DIGIT_MAP = str.maketrans("०१२३४५६७८९௦௧௨௩௪௫௬௭௮௯", "01234567890123456789")
DIGITS = "0-9०-९௦-௯"
_POINT = {"en": "point", "ta": "புள்ளி", "hi": "दशमलव", "sa": "दशमलव"}

# A number: digits with optional , groups and an optional decimal part, then an optional suffix
# (English 1st/2nd, Tamil ஆம்/-ஆம்/ம் for "the tenth"). Group 'num' is the number itself.
_NUMBER = re.compile(
    rf"(?<![\w.,/:\-–])(?P<num>[{DIGITS}]+(?:,[{DIGITS}]{{2,3}})*(?:\.[{DIGITS}]+)?)"
    r"(?P<suffix>st|nd|rd|th|-?ஆம்|ம்)?"
)


@dataclass(frozen=True)
class NumberMatch:
    start: int
    end: int
    text: str
    words: str | None     # None: flag it, do not change it


def _plain(num: str) -> str:
    return num.translate(_DIGIT_MAP)


def _grouping_ok(num: str) -> bool:
    """1,234,567 (international) or 12,34,567 (Indian); not 1,2,3."""
    if "," not in num:
        return True
    whole = num.split(".")[0]
    parts = whole.split(",")
    if not (1 <= len(parts[0]) <= 3) or len(parts[-1]) != 3:
        return False
    middle = parts[1:-1]
    return all(len(p) == 3 for p in middle) or all(len(p) == 2 for p in middle)


def _cardinal(n: int, lang: str) -> str:
    if lang == "en":
        from num2words import num2words  # noqa: PLC0415

        return num2words(n).replace(",", "")  # "two thousand, three hundred": no pause
    from indic_numtowords import num2words as indic  # noqa: PLC0415

    return indic(n, lang=lang)


def _tamil_ordinal(words: str) -> str | None:
    """பத்து -> பத்தாம், நூறு -> நூறாம், ஆயிரம் -> ஆயிரமாம், கோடி -> கோடியாம்."""
    if words.endswith("ு"):
        return words[:-1] + "ாம்"
    if words.endswith("ம்"):
        return words[:-2] + "மாம்"
    if words.endswith(("ி", "ை")):
        return words + "யாம்"
    return None


def to_words(token: str, lang: str, suffix: str = "") -> str | None:
    """Words for one number token in `lang`, or None when it should be checked by hand."""
    if lang not in LANGS:
        return None
    num = _plain(token)
    if not re.fullmatch(r"\d+(?:,\d{2,3})*(?:\.\d+)?", num) or not _grouping_ok(num):
        return None
    whole, _, frac = num.replace(",", "").partition(".")
    if (len(whole) > 1 and whole.startswith("0")) or len(whole) > 12:
        return None  # 007, phone numbers, ISBNs: read digit by digit by a person's choice
    n = int(whole)
    try:
        if suffix and frac:
            return None
        if suffix in ("st", "nd", "rd", "th"):
            if lang != "en":
                return None
            from num2words import num2words  # noqa: PLC0415

            return num2words(n, to="ordinal").replace(",", "")
        if suffix:  # Tamil ஆம் / ம்
            return _tamil_ordinal(_cardinal(n, "ta")) if lang == "ta" else None
        if lang == "en" and not frac and "," not in num and len(whole) == 4 and 1100 <= n <= 2099:
            from num2words import num2words  # noqa: PLC0415

            return num2words(n, to="year").replace(",", "")  # 1999 -> nineteen ninety-nine
        words = _cardinal(n, lang)
        if frac:
            digits = " ".join(_cardinal(int(d), lang) for d in frac)
            words = f"{words} {_POINT[lang]} {digits}"
        return words
    except (KeyError, ValueError, IndexError, OverflowError, NotImplementedError):
        return None


def find_numbers(text: str, lang: str) -> list[NumberMatch]:
    out = []
    for m in _NUMBER.finditer(text):
        num, suffix = m.group("num"), (m.group("suffix") or "").lstrip("-")
        start, end = m.start(), m.end()
        nxt, nxt2 = text[end:end + 1], text[end + 1:end + 2]
        prev, prev2 = text[start - 1:start] if start else "", text[start - 2:start - 1] if start > 1 else ""
        glued = nxt.isalnum() or nxt == "_"                       # 4G, 10x
        joined = nxt in ".:/,-–" and nxt2.isdigit()          # 1.2.3, 10:30, 1/2, 1990-95
        joined = joined or (nxt in "./" and nxt2.isalpha())  # 1.E.8, 3/a: a section number
        joined = joined or (prev in "-–" and prev2.isdigit())  # the 95 of 1990-95
        words = None if glued or joined else to_words(num, lang, suffix)
        out.append(NumberMatch(start, end, text[start:end], words))
    return out


def expand(text: str, lang: str) -> tuple[str, list[tuple[int, int, str, str]]]:
    """Replace every number that can be read safely. Returns the new text and the changes as
    (start, end, before, after), with positions in the new text."""
    pieces, changes, pos, shift = [], [], 0, 0
    for m in find_numbers(text, lang):
        if m.words is None:
            continue
        pieces.append(text[pos:m.start])
        new_start = m.start + shift
        pieces.append(m.words)
        changes.append((new_start, new_start + len(m.words), m.text, m.words))
        shift += len(m.words) - (m.end - m.start)
        pos = m.end
    pieces.append(text[pos:])
    return "".join(pieces), changes


__all__ = ["DIGITS", "LANGS", "NumberMatch", "expand", "find_numbers", "to_words"]
