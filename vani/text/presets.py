"""Starter verses for the Mantras page (traditional texts, out of copyright).

These are plain data: add, remove or edit entries freely. Each needs a name,
a language code (sa, hi, ta) and the text in its own script.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Verse:
    name: str
    lang: str
    text: str


PRESETS: tuple[Verse, ...] = (
    Verse("Gayatri mantra", "sa",
          "ॐ भूर्भुवः स्वः ।\n"
          "तत्सवितुर्वरेण्यं भर्गो देवस्य धीमहि ।\n"
          "धियो यो नः प्रचोदयात् ॥"),
    Verse("Mahamrityunjaya mantra", "sa",
          "ॐ त्र्यम्बकं यजामहे सुगन्धिं पुष्टिवर्धनम् ।\n"
          "उर्वारुकमिव बन्धनान्मृत्योर्मुक्षीय माऽमृतात् ॥"),
    Verse("Om Namah Shivaya", "sa", "ॐ नमः शिवाय ॥"),
    Verse("Thirukkural 1", "ta",
          "அகர முதல எழுத்தெல்லாம் ஆதி\n"
          "பகவன் முதற்றே உலகு."),
)

# Used by tests and the voice spike only (not shown as a preset).
HINDI_SAMPLE = Verse("Om Jai Jagdish Hare (first line)", "hi", "ॐ जय जगदीश हरे, स्वामी जय जगदीश हरे ।")


def by_name(name: str) -> Verse:
    for v in PRESETS:
        if v.name == name:
            return v
    raise KeyError(name)
