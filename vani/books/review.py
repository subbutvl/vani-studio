"""Module 4.8: cleaning and checking a book's chapters (the Books page and --scan use this).

    clean_chapter(book, ch, opts=None, force=False) -> CleanResult   raw text -> cleaner -> checkpoint
    scan_chapter(book, ch) -> list[TextWarning]                      the chapter's open warnings
    scan_cli(folder, chapter=None, clean=False) -> exit code          --scan books\\<book>
"""

from __future__ import annotations

from pathlib import Path

from vani.books.project import Book, Chapter
from vani.text import scan as sc
from vani.text.clean import CleanOptions, CleanResult, clean


class ChapterEdited(RuntimeError):
    """The chapter has your own edits; cleaning again from the raw text would undo them."""


def clean_chapter(book: Book, ch: str | Chapter, opts: CleanOptions | None = None,
                  force: bool = False) -> CleanResult:
    c = book.chapter(ch)
    if c.status in ("review", "ready") and not force:
        raise ChapterEdited(f"“{c.title}” has your edits; cleaning it again starts from the extracted text "
                            "and loses them.")
    result = clean(book.read(c, raw=True), book.lang, opts or CleanOptions())
    book.save(c, result.text, status="cleaned")
    return result


def scan_chapter(book: Book, ch: str | Chapter) -> list[sc.TextWarning]:
    c = book.chapter(ch)
    return sc.scan(book.read(c), book.lang, c.kept)


def _pick(book: Book, chapter: str | None) -> list[Chapter]:
    if not chapter:
        return list(book.chapters)
    if chapter.isdigit():
        n = int(chapter)
        if not 1 <= n <= len(book.chapters):
            raise ValueError(f"--chapter {chapter}: the book has {len(book.chapters)} chapters.")
        return [book.chapters[n - 1]]
    return [book.chapter(chapter)]


def scan_cli(folder: str | Path, chapter: str | None = None, do_clean: bool = False, out=print,
             limit: int = 50) -> int:
    """--scan: list each chapter's warnings as file:line:col. --clean cleans chapters that are
    still as extracted first (chapters you edited are left alone)."""
    try:
        folder = Path(folder)
        if not (folder / "book.json").is_file() and not folder.is_absolute():
            from vani.core import paths  # noqa: PLC0415

            if (paths.books_dir() / folder / "book.json").is_file():
                folder = paths.books_dir() / folder
        book = Book.open(folder)
        chapters = _pick(book, chapter)
    except (ValueError, KeyError, OSError) as exc:
        out(f"Cannot scan: {exc}")
        return 1
    total: dict[str, int] = {}
    out(f"{book.title}  ({book.lang or 'language unknown'})  {book.folder}")
    for c in chapters:
        if do_clean and c.status == "extracted":
            r = clean_chapter(book, c)
            out(f"  {c.file}: {r.summary()}")
        text = book.read(c)
        ws = sc.scan(text, book.lang, c.kept)
        for k, v in sc.counts(ws).items():
            total[k] = total.get(k, 0) + v
        if not ws:
            out(f"  {c.file}.txt: no warnings  [{c.status}]")
            continue
        out(f"  {c.file}.txt: {len(ws)} warning{'s' if len(ws) != 1 else ''}  [{c.status}]")
        for w in ws[:limit]:
            line, col = sc.line_col(text, w.start)
            shown = w.text if len(w.text) <= 60 else w.text[:57] + "..."
            fix = f"  -> {w.fix[:60]}" if w.fix else ""
            out(f"    {c.file}.txt:{line}:{col}  {sc.LABELS[w.kind]}: «{shown}»{fix}")
        if len(ws) > limit:
            out(f"    ... and {len(ws) - limit} more")
    if total:
        out("Total: " + ", ".join(f"{v} {sc.LABELS[k].lower()}" for k, v in total.items()))
    else:
        out("No warnings: the chapters are ready to be passed.")
    return 0


__all__ = ["ChapterEdited", "clean_chapter", "scan_chapter", "scan_cli"]
