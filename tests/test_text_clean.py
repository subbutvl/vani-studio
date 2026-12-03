"""Modules 4.3-4.5: numbers to words, old Tamil fonts, and the auto-cleaner."""

import pytest

from vani.text import legacy_tamil, numbers
from vani.text.clean import CleanOptions, clean

BAMINI = "jkpo; nkhop vd;gJ mofhd nkhop MFk;"
BAMINI_UNICODE = "தமிழ் மொழி என்பது அழகான மொழி ஆகும்"


@pytest.mark.parametrize("token, lang, words", [
    ("2,345", "en", "two thousand three hundred and forty-five"),
    ("1,00,000", "ta", "ஒரு லட்சம்"),
    ("1,00,000", "hi", "एक लाख"),
    ("108", "sa", "अष्टाधिकशतम्"),
    ("1999", "en", "nineteen ninety-nine"),
    ("3.5", "en", "three point five"),
    ("3.5", "ta", "மூன்று புள்ளி ஐந்து"),
    ("௧௨", "ta", "பன்னிரண்டு"),
    ("१२", "hi", "बारह"),
])
def test_to_words(token, lang, words):
    assert numbers.to_words(token, lang) == words


def test_ordinals_and_what_is_left_alone():
    assert numbers.to_words("21", "en", "st") == "twenty-first"
    assert numbers.to_words("10", "ta", "ஆம்") == "பத்தாம்"
    for token in ("007", "1,2,3", "1234567890123"):
        assert numbers.to_words(token, "en") is None
    found = {m.text: m.words for m in numbers.find_numbers("ref 1.2.3 at 10:30 in 1990-95, 4G and 1.E.8", "en")}
    assert all(v is None for v in found.values()) and "4" in found and "1990" in found


def test_expand_reports_changes():
    text, changes = numbers.expand("He paid 50 for 2 books.", "en")
    assert text == "He paid fifty for two books."
    assert [(text[s:e], before) for s, e, before, _after in changes] == [("fifty", "50"), ("two", "2")]


def test_legacy_tamil():
    assert legacy_tamil.candidates(BAMINI)
    assert legacy_tamil.convert(BAMINI) == (BAMINI_UNICODE, "Bamini")
    assert legacy_tamil.looks_legacy(BAMINI) > 0.8
    for plain in ("The quick brown fox jumps over the lazy dog.", BAMINI_UNICODE):
        assert not legacy_tamil.candidates(plain) and legacy_tamil.looks_legacy(plain) == 0


def test_clean_english():
    raw = ("  It was 1999 and he paid ₹500 for 3 kg of rice at 50% off & more, see 1990-95.   Then a very long "
           "line that keeps going and going without an end\nof sentence, so it is joined to the next line here. "
           "And a word that is broken over the line, chil-\ndren.\n\n* * *\n\n• First\n• Second\n\n\n\n"
           "Page [Page 12 needs OCR] and www.site.org/2020 stay.\n")
    r = clean(raw, "en")
    assert r.text.startswith("It was nineteen ninety-nine and he paid five hundred rupees for three kg of rice "
                             "at fifty percent off and more, see 1990-95. Then")
    assert "without an end of sentence" in r.text and "children." in r.text
    assert "* * *" not in r.text and "First\nSecond" in r.text and "\n\n\n" not in r.text
    assert "[Page 12 needs OCR]" in r.text and "www.site.org/2020" in r.text
    for c in r.changes:  # every change points at its new text
        assert r.text[c.start:c.end].strip() == c.after.strip()
    assert r.count("number") == 3 and "3 numbers" in r.summary()
    # Short lines (verse) are not joined.
    verse = "அகர முதல எழுத்தெல்லாம் ஆதி\nபகவன் முதற்றே உலகு"
    assert clean(verse, "ta").text == verse


def test_clean_tamil_and_options():
    r = clean("10ஆம் தேதி ₹1,00,000 கொடுத்தார். 25% வரி.", "ta")
    assert r.text == "பத்தாம் தேதி ஒரு லட்சம் ரூபாய் கொடுத்தார். இருபத்து ஐந்து சதவீதம் வரி."
    off = clean("He had 3 cats.", "en", CleanOptions(numbers=False))
    assert off.text == "He had 3 cats." and not off.changes
    assert clean("Nothing to do here.", "en").summary() == "The cleaner changed nothing."
