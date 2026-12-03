"""Module 4.4: Tamil typed in an old (pre-Unicode) font encoding, such as Bamini or TSCII.

    looks_legacy(text) -> float           0..1: how sure we are that this is old-font Tamil
    convert(text) -> (text, encoding)     to Unicode Tamil; ValueError when no encoding fits

Text typed with an old font looks like Latin letters and signs ("jkpo; nkhop" in Bamini is
"தமிழ் மொழி"), or like accented Latin letters (TAB, TAM, TSCII). open-tamil (MIT) has a
converter for each encoding; its own guesser often fails on short passages, so here every
encoding is tried and the one whose result is the most plausible Tamil wins.

Note: PDFs made with old fonts are a different problem. Their text layer maps letters to the
wrong characters, not to an encoding, and cannot be converted; those pages need OCR.
"""

from __future__ import annotations

import contextlib
import io
import re

from vani.books.extract import garbled_score

# The encodings tried, most common first. Each has <name>2unicode in tamil.txt2unicode.
ENCODINGS = ("bamini", "tscii", "tab", "tam", "anjal", "kavipriya", "murasoli", "nakkeeran",
             "dinamani", "dinathanthy", "shreelipi", "softview", "indoweb", "boomi", "pallavar")
NAMES = {"bamini": "Bamini", "tscii": "TSCII", "tab": "TAB", "tam": "TAM", "anjal": "Anjal"}

_TAMIL = re.compile(r"[஀-௿]")
_INSIDE_SIGN = re.compile(r"\w[;\]\[{}`~^|\\]|[;\]\[{}`~^|\\]\w")  # jkpo; nkhop: ; is a pulli
_HIGH_LATIN = re.compile(r"[¡-ÿŒœŠšŸŽžƒˆ˜–-›]")


def _quality(text: str) -> float:
    """How much `text` looks like real Unicode Tamil: share of Tamil letters among letters,
    times the share of Tamil words that can exist."""
    letters = [c for c in text if c.isalpha() or "஀" <= c <= "௿"]
    if not letters:
        return 0.0
    tamil = sum(1 for c in letters if "஀" <= c <= "௿") / len(letters)
    bad, words = garbled_score(text)
    return tamil * (1 - bad) if words else 0.0


def _converter(name: str):
    from tamil import txt2unicode  # noqa: PLC0415

    return getattr(txt2unicode, f"{name}2unicode", None)


def candidates(text: str) -> bool:
    """Cheap test: could this be old-font Tamil at all? (No Tamil letters, and either Latin
    words with signs inside them, or many accented Latin letters.)"""
    if _TAMIL.search(text):
        return False
    words = text.split()
    if len(words) < 2:
        return False
    signs = sum(1 for w in words if _INSIDE_SIGN.search(w)) / len(words)
    letters = [c for c in text if not c.isspace()]
    high = sum(1 for c in letters if _HIGH_LATIN.match(c)) / max(1, len(letters))
    return signs >= 0.25 or high >= 0.3


def convert(text: str) -> tuple[str, str]:
    """The best Unicode reading of old-font Tamil, and the encoding's name."""
    best, best_q, best_name = "", 0.0, ""
    for name in ENCODINGS:
        fn = _converter(name)
        if fn is None:
            continue
        try:
            with contextlib.redirect_stdout(io.StringIO()):  # open-tamil prints its doubts
                out = fn(text)
        except Exception:  # noqa: BLE001 - a converter that chokes simply does not fit
            continue
        q = _quality(out)
        if q > best_q:
            best, best_q, best_name = out, q, name
    if best_q < 0.8:
        raise ValueError("This does not read as Tamil in any old font encoding the app knows.")
    return best, NAMES.get(best_name, best_name.capitalize())


def looks_legacy(text: str) -> float:
    if not candidates(text):
        return 0.0
    try:
        out, _name = convert(text)
    except ValueError:
        return 0.0
    return _quality(out)


__all__ = ["ENCODINGS", "candidates", "convert", "looks_legacy"]
