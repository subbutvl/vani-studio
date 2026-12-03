"""Pronunciation fixes: words the voice gets wrong, respelled before speaking.

The list is pronunciations.json beside config.json (created empty the first
time --recite runs). One table per language, plus "all":

    {
      "sa": {"त्र्यम्बकं": "त्रि-अम्बकम्"},
      "ta": {},
      "hi": {},
      "all": {}
    }

Only whole words are replaced, so a fix for one word never changes part of a
longer word. The text shown on the page is never changed, only what is spoken.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from vani.core import paths

log = logging.getLogger(__name__)

FILENAME = "pronunciations.json"
EXAMPLE = {
    "_help": "Words the voice says wrongly, and how to spell them so it says them right. "
             "Whole words only. Edit, then make the track again.",
    "sa": {},
    "ta": {},
    "hi": {},
    "all": {},
}

# A "word character": letters and the vowel signs/virama of Devanagari and Tamil.
_WORD = r"[\wऀ-ॣ०-ॿ꣠-ꣿ஀-௿‌‍]"


def table_path() -> Path:
    return paths.app_root() / FILENAME


def load_table(path: Path | None = None) -> dict[str, dict[str, str]]:
    path = path or table_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("Ignoring %s: %s", path, exc)
        return {}
    return {k: {str(a): str(b) for a, b in v.items()} for k, v in data.items()
            if isinstance(v, dict) and not k.startswith("_")}


def apply(text: str, lang: str, table: dict[str, dict[str, str]] | None = None) -> str:
    """Replace each listed whole word with its respelling (language table, then "all")."""
    import unicodedata  # noqa: PLC0415

    table = load_table() if table is None else table
    fixes = {**table.get("all", {}), **table.get(lang, {})}
    if not fixes:
        return text
    fixes = {unicodedata.normalize("NFC", k): v for k, v in fixes.items() if k.strip()}
    pattern = re.compile(rf"(?<!{_WORD})(" + "|".join(
        re.escape(k) for k in sorted(fixes, key=len, reverse=True)) + rf")(?!{_WORD})")
    return pattern.sub(lambda m: fixes[m.group(1)], unicodedata.normalize("NFC", text))


def write_example(path: Path | None = None) -> Path:
    """Create pronunciations.json with empty tables if it does not exist yet."""
    path = path or table_path()
    if not path.exists():
        path.write_text(json.dumps(EXAMPLE, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
