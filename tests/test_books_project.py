"""Module 4.2: the book folder (book.json and plain-text chapters) and the --extract CLI."""

import json

import pytest

from test_books_extract import make_epub
from vani import app
from vani.books import project as bp
from vani.core import paths


@pytest.fixture
def book(fake_exe, tmp_path):
    paths.ensure_dirs()
    return bp.Book.create(make_epub(tmp_path / "kural.epub"))


def test_create_writes_the_folder(book, fake_exe, tmp_path):
    assert book.folder.parent == fake_exe / "books"
    assert book.folder.name == "kural"  # a Tamil title has no ASCII name: the file name is used
    data = json.loads((book.folder / "book.json").read_text(encoding="utf-8"))
    assert data["title"] == "திருக்குறள்" and data["lang"] == "ta"
    assert data["source"]["name"] == "kural.epub" and len(data["source"]["sha256"]) == 64
    assert [c["file"] for c in data["chapters"]] == ["001", "002", "003_second"]
    for c in book.chapters:
        assert book.path(c).is_file() and book.path(c, raw=True).is_file()
        assert book.read(c) == book.read(c, raw=True) and c.status == "extracted"
    assert not book.source_changed()
    again = bp.Book.create(tmp_path / "kural.epub", lang="sa", title="Kural second copy")
    assert again.folder.name == "kural-second-copy" and again.lang == "sa"
    assert [b.title for b in bp.list_books()] == ["திருக்குறள்", "Kural second copy"]
    with pytest.raises(ValueError, match="Unknown language"):
        bp.Book.create(tmp_path / "kural.epub", lang="fr")


def test_save_review_and_the_gate(book):
    c = book.chapters[0]
    book.save(c, book.read(c) + "\n\nA line I added.")
    assert c.status == "review" and book.read(c, raw=True) != book.read(c)
    with pytest.raises(bp.NotReady, match="2 open warnings"):
        book.mark_ready(c, ["w1", "w2"])
    book.mark_ready(c)
    assert book.is_ready(c) and c.status == "ready"
    reopened = bp.Book.open(book.folder)
    assert reopened.is_ready(c.id)
    # Changed outside the app (Notepad): no longer the text that was passed.
    book.path(c).write_text("Something else\n", encoding="utf-8")
    assert not book.is_ready(c)
    book.save(c, "Something else, edited in the app")
    assert c.status == "review" and c.ready_sha is None
    book.save(c, "Cleaned", status="cleaned")
    assert c.status == "cleaned"
    book.keep(c, "number:12:abc")
    book.keep(c, "number:12:abc")
    assert bp.Book.open(book.folder).chapter(c.id).kept == ["number:12:abc"]
    book.keep(c, "number:12:abc", on=False)
    assert c.kept == []


def test_ocr_pages_block_ready(book):
    c = book.chapters[1]
    c.needs_ocr = [4]
    with pytest.raises(bp.NotReady):
        book.mark_ready(c)


def test_split_and_merge(book):
    c = book.chapters[2]
    text = book.read(c)
    at = text.index("Second section text.")
    new = book.split(c, at)
    assert [x.id for x in book.chapters] == ["c001", "c002", "c003", "c003-2"]
    assert book.read(c) == "Second" and book.read(new).startswith("Second section text.")
    assert new.title == "Second section text." and new.file == "004_second-section-text"
    with pytest.raises(ValueError):
        book.split(c, 0)
    book.merge(c)
    assert [x.id for x in book.chapters] == ["c001", "c002", "c003"]
    assert book.read(c) == "Second\n\nSecond section text.\n\nMore of it."
    with pytest.raises(ValueError, match="last chapter"):
        book.merge(c)


def test_book_json_falls_back_to_the_backup(book):
    book.save(book.chapters[0], "Edited")
    (book.folder / "book.json").write_text("{ broken", encoding="utf-8")
    again = bp.Book.open(book.folder)
    assert [c.id for c in again.chapters] == ["c001", "c002", "c003"]
    with pytest.raises(ValueError, match="not a book folder"):
        bp.Book.open(book.folder / "chapters")


def test_extract_cli(fake_exe, tmp_path, capsys):
    epub = make_epub(tmp_path / "kural.epub")
    assert app.main(["--extract", str(epub), "--chapters", "2-3", "--book-lang", "ta"]) == 0
    out = capsys.readouterr().out
    assert "->" in out and "  1. " in out and "  2. Second" in out and "  3." not in out
    book = bp.list_books()[0]
    assert [c.id for c in book.chapters] == ["c002", "c003"]
    assert app.main(["--extract", str(tmp_path / "nothing.epub")]) == 1
    assert "Cannot extract" in capsys.readouterr().out
    assert app.main(["--extract", str(epub), "--pages", "x-y"]) == 1
