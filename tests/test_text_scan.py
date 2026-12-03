"""Modules 4.6-4.8: the warning scanner, the AI cleanup round trip, and --scan."""

import time

import pytest

from test_books_extract import make_epub
from test_text_clean import BAMINI, BAMINI_UNICODE
from vani import app
from vani.books import project as bp
from vani.books import review
from vani.text import ai_prompt
from vani.text.clean import clean
from vani.text.scan import MAX_SENTENCE, roman_value, scan, sentences

LONG = "And then he went on walking, " * 10 + "and stopped."
DIRTY = (f"Chapter IV\n\nIn 1990-95 he sent mail to bob@example.com. He wrote 3 notes ⌘.\n\n{LONG}\n\n"
         "[Page 12 needs OCR]")


def test_all_kinds_found():
    ws = scan(DIRTY, "en")
    kinds = {w.kind for w in ws}
    assert kinds == {"roman", "number", "symbol", "long_sentence", "no_text"}
    by = {w.text: w for w in ws}
    assert by["IV"].fix == "four" and by["3"].fix == "three" and by["1990-95"].fix is None
    assert by["bob@example.com"].kind == "symbol" and by["⌘"].kind == "symbol"
    assert len(LONG) > MAX_SENTENCE
    ta = scan(f"அவன் Google நிறுவனத்தில் பணி செய்தான்.\n\n{BAMINI}", "ta")
    assert [(w.kind, w.text) for w in ta] == [("mixed_script", "Google"), ("legacy_tamil", BAMINI)]
    assert ta[1].fix == BAMINI_UNICODE
    pages = "\n\n".join(f"[Page {n} needs OCR]" for n in range(2, 6))
    assert {w.kind for w in scan(f"தமிழ் உரை.\n\n{pages}", "ta")} == {"no_text"}
    assert [w.kind for w in scan("He met राम there.", "en")] == ["mixed_script"]


def test_clean_text_has_no_warnings():
    text = clean("Mr. Darcy said I was 21 then. It was a fine day, and they walked to the river.\n\n"
                 "அகர முதல எழுத்தெல்லாம்", "en").text
    assert [w for w in scan(text, "en") if w.kind != "mixed_script"] == []
    assert scan("It was a fine day. Mr. Bennet and Mrs. Hill walked to the river.", "en") == []


def test_roman_rules():
    assert roman_value("XIV") == 14 and roman_value("MCMXCIX") == 1999
    ws = {w.text: w.fix for w in scan("Henry VIII met I. Part I and CHAPTER X. I'm sure. A V shape.", "en")}
    assert ws == {"VIII": "the eighth", "I": "one", "X": "ten"}


def test_sentences_and_keep():
    t = "Mr. Darcy met Mrs. Bennet. He left.\nA new line"
    assert [t[a:b] for a, b in sentences(t)] == ["Mr. Darcy met Mrs. Bennet.", "He left.", "A new line"]
    ws = scan("He had 3 cats. She had 3 dogs.", "en")
    assert len(ws) == 2 and ws[0].key != ws[1].key
    assert len(scan("He had 3 cats. She had 3 dogs.", "en", kept=[ws[0].key])) == 1
    assert scan("He had 3 cats. She had 3 dogs.", "en", kept=[ws[0].keep_all_key]) == []


def test_prompt_round_trip():
    text = "Intro line.\n\nIn 1990-95 he wrote IV books. More text here.\n\nHe lived at 10:30 street."
    ws = scan(text, "en")
    prompt, ticket = ai_prompt.cleanup_prompt(text, ws, "en")
    assert "[[1]]In 1990-95 he wrote IV books.[[/1]]" in prompt
    assert "[[2]]He lived at 10:30 street.[[/2]]" in prompt and len(ticket.passages) == 2
    answer = ("Here you go:\n[[1]]From nineteen ninety to ninety-five he wrote four books.[[/1]]\n"
              "[[2]]He lived at half past ten street.[[/2]]")
    new, done = ai_prompt.apply_answer(text, ticket, answer)
    assert new == ("Intro line.\n\nFrom nineteen ninety to ninety-five he wrote four books. More text here."
                   "\n\nHe lived at half past ten street.")
    assert done.replaced == [1, 2] and scan(new, "en") == []
    with pytest.raises(ai_prompt.AnswerError, match="missing passage 2"):
        ai_prompt.apply_answer(text, ticket, "[[1]]x[[/1]]")
    with pytest.raises(ai_prompt.AnswerError, match="none of the"):
        ai_prompt.apply_answer(text, ticket, "Sorry, I cannot help.")
    # Text edited after the copy: moved passages still apply, changed ones are skipped.
    edited = "A new first line.\n" + text.replace("10:30 street", "ten thirty street")
    new, done = ai_prompt.apply_answer(edited, ticket, answer)
    assert done.replaced == [1] and done.skipped == [2] and "ten thirty street" in new
    assert "skipped" in done.summary()
    with pytest.raises(ValueError, match="nothing flagged"):
        ai_prompt.cleanup_prompt("Fine.", [], "en")


def test_speed_40k_words():
    para = ("It was in 1999 that Mr. Bennet, with 3 daughters and Chapter IV, wrote to bob@example.com about "
            "the 1990-95 accounts. The day passed much as the day before had done, quietly. ")
    text = "\n\n".join([para] * 1400)  # about 40,000 words
    assert len(text.split()) >= 40000
    t = time.perf_counter()
    cleaned = clean(text, "en").text
    ws = scan(cleaned, "en")
    assert time.perf_counter() - t < 2.0 and len(ws) >= 1400 * 3


@pytest.fixture
def book(fake_exe, tmp_path):
    from vani.core import paths

    paths.ensure_dirs()
    b = bp.Book.create(make_epub(tmp_path / "kural.epub"))
    b.set_lang("en")
    return b


def test_review_clean_and_scan(book, capsys):
    c = book.chapters[0]
    book.path(c, raw=True).write_text("He had 3 cats in 1990-95.\n\n[Page 4 needs OCR]\n", encoding="utf-8")
    c.needs_ocr = [4]
    r = review.clean_chapter(book, c)
    assert book.read(c) == "He had three cats in 1990-95.\n\n[Page 4 needs OCR]" and c.status == "cleaned"
    assert r.count("number") == 1
    ws = review.scan_chapter(book, c)
    assert [w.kind for w in ws] == ["number", "no_text"]
    book.keep(c, ws[0].key)
    assert [w.kind for w in review.scan_chapter(book, c)] == ["no_text"]
    # Typing the page in clears its OCR mark; your edit is then protected from cleaning.
    book.save(c, "He had three cats in nineteen ninety.\n\nThe page, typed in.")
    assert c.needs_ocr == [] and c.status == "review"
    with pytest.raises(review.ChapterEdited):
        review.clean_chapter(book, c)
    assert app.main(["--scan", str(book.folder), "--chapter", "1"]) == 0
    out = capsys.readouterr().out
    assert "001.txt: no warnings" in out
    assert app.main(["--scan", book.folder.name, "--clean"]) == 0
    out = capsys.readouterr().out
    assert "Total:" in out or "No warnings" in out
    assert app.main(["--scan", str(book.folder), "--chapter", "9"]) == 1
    assert "has 3 chapters" in capsys.readouterr().out
