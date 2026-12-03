"""Module 2.1: verse text cleaning and splitting (no AI)."""

import unicodedata

import pytest

from vani.text import indic
from vani.text.presets import HINDI_SAMPLE, PRESETS, by_name


def test_gayatri_splits_into_three_segments():
    segs = indic.split_segments(by_name("Gayatri mantra").text, "sa")
    assert [s.end for s in segs] == ["danda", "danda", "double"]
    assert segs[0].text == "ॐ भूर्भुवः स्वः"
    assert indic.summary(segs) == "2 half-lines, 1 verse"


def test_verse_numbers_are_not_spoken():
    text = "धर्मक्षेत्रे कुरुक्षेत्रे समवेता युयुत्सवः ।\nमामकाः पाण्डवाश्चैव किमकुर्वत सञ्जय ॥१॥\nदृष्ट्वा तु ॥ २ ॥"
    segs = indic.split_segments(text, "sa")
    assert all(not any(ch.isdigit() for ch in s.text) for s in segs)
    assert [s.end for s in segs] == ["danda", "double", "double"]


def test_ascii_pipes_count_as_dandas():
    segs = indic.split_segments("ॐ नमः शिवाय | ॐ नमः शिवाय ||3||", "sa")
    assert [s.end for s in segs] == ["danda", "double"]
    assert indic.normalize("a || b | c") == "a ॥ b । c"


def test_tamil_splits_on_lines_and_ends_with_a_full_pause():
    segs = indic.split_segments(by_name("Thirukkural 1").text, "ta")
    assert [s.end for s in segs] == ["line", "double"]
    assert segs[1].text.endswith("உலகு.")


def test_blank_line_between_stanzas_is_a_full_pause():
    segs = indic.split_segments("ஒன்று\nஇரண்டு\n\nமூன்று", "ta")
    assert [s.end for s in segs] == ["line", "double", "double"]


def test_nfc_and_odd_spaces():
    decomposed = unicodedata.normalize("NFD", "शिवाय")
    assert indic.normalize(decomposed + "  ।") == "शिवाय ।"
    assert "‍" in indic.normalize("क्‍ष")  # ZWJ kept: it changes how the conjunct renders


@pytest.mark.parametrize("verse", PRESETS + (HINDI_SAMPLE,), ids=lambda v: v.name)
def test_presets_are_clean_and_match_their_language(verse):
    assert indic.check_language(verse.text, verse.lang) is None
    assert indic.split_segments(verse.text, verse.lang)
    assert indic.normalize(verse.text) == indic.normalize(indic.normalize(verse.text))  # idempotent


def test_detect_script_and_warnings():
    assert indic.detect_script("ॐ नमः शिवाय ॥") == "deva"
    assert indic.detect_script("உலகு") == "taml"
    assert indic.detect_script("om namah shivaya") == "latn"
    assert indic.detect_script("ॐ नमः shivaya namah om") == "mixed"
    assert indic.detect_script("॥ १ ॥") == "none"
    assert "Tamil" in indic.check_language("ॐ नमः शिवाय", "ta")
    assert indic.check_language("", "sa") == "There is no text to recite."
    assert "Unknown language" in indic.check_language("x", "fr")


def test_punctuation_only_pieces_are_dropped():
    assert indic.split_segments("।।\n॥ ॥\n", "sa") == []
