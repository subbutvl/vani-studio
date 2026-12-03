"""Module 4.2: a book is a folder of plain-text chapters.

    books/<book>/book.json                  title, author, language, source file, chapters in order
    books/<book>/chapters/001_<name>.raw.txt   as extracted; never changed
    books/<book>/chapters/001_<name>.txt       the clean checkpoint you edit (starts as a copy)

    Book.create(source, lang=None, ids=None, pages=None) -> Book    extract and save
    Book.open(folder) -> Book;  list_books() -> list[Book]
    book.chapters; read(ch, raw=False); save(ch, text); split(ch, at); merge(ch)
    set_status(ch, status); keep(ch, key); mark_ready(ch, open_warnings=()); is_ready(ch)

The source file is not copied: book.json keeps its path, size and SHA-256 hash. Chapter files
are numbered in the order they were made, so a split never renames anything; book.json holds
the reading order. book.json is written with a .bak copy of the previous version.

A chapter is extracted -> cleaned -> review -> ready. mark_ready() refuses while warnings are
open, and stores the hash of the text; any later save puts the chapter back to review, and
is_ready() checks the hash, so Phase 5 never reads text that changed after you passed it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from vani.books import extract as ex
from vani.core import paths
from vani.core.cancel import CancelToken, ProgressFn, no_progress

Status = Literal["extracted", "cleaned", "review", "ready"]
STATUSES: tuple[Status, ...] = ("extracted", "cleaned", "review", "ready")
BOOK_FILE = "book.json"
VERSION = 1


class NotReady(ValueError):
    """mark_ready() while the chapter still has open warnings."""

    def __init__(self, warnings) -> None:
        self.warnings = list(warnings)
        n = len(self.warnings)
        super().__init__(f"This chapter still has {n} open warning{'s' if n != 1 else ''}. "
                         "Fix each one, or mark it Keep as is.")


@dataclass
class Chapter:
    id: str
    title: str
    file: str                      # "007_chapter-i": chapters/<file>.txt and <file>.raw.txt
    level: int = 1
    source: str = ""
    pages: list[int] | None = None  # [first, last] for a PDF part
    needs_ocr: list[int] = field(default_factory=list)
    status: Status = "extracted"
    kept: list[str] = field(default_factory=list)  # warning keys marked Keep as is
    ready_sha: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def is_ready(self) -> bool:
        return self.status == "ready" and self.ready_sha is not None


def _slug(text: str, limit: int = 40) -> str:
    """ASCII file-name part ("Chapter I." -> "chapter-i"); "" for a title in Tamil or Hindi."""
    t = unicodedata.normalize("NFKD", text)
    t = "".join(c for c in t if c.isascii())
    t = re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-").lower()
    return t[:limit].strip("-")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_text(path: Path, text: str) -> None:
    """Write via a temporary file, so a crash never leaves half a chapter."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


class Book:
    def __init__(self, folder: Path, data: dict) -> None:
        self.folder = folder
        self.data = data
        self.chapters = [Chapter(**c) for c in data.get("chapters", [])]

    # ---------- properties
    @property
    def title(self) -> str:
        return self.data.get("title", self.folder.name)

    @property
    def author(self) -> str:
        return self.data.get("author", "")

    @property
    def lang(self) -> str:
        return self.data.get("lang", "")

    @property
    def source(self) -> dict:
        return self.data.get("source", {})

    @property
    def notes(self) -> list[str]:
        return self.data.get("notes", [])

    def chapter(self, ch: str | Chapter) -> Chapter:
        cid = ch.id if isinstance(ch, Chapter) else ch
        for c in self.chapters:
            if c.id == cid:
                return c
        raise KeyError(f"No chapter {cid!r} in {self.title}")

    def path(self, ch: str | Chapter, raw: bool = False) -> Path:
        c = self.chapter(ch)
        return self.folder / "chapters" / f"{c.file}{'.raw' if raw else ''}.txt"

    # ---------- create / open
    @classmethod
    def create(cls, source: str | Path, lang: str | None = None, ids=None, pages: tuple[int, int] | None = None,
               title: str | None = None, root: Path | None = None, progress: ProgressFn = no_progress,
               cancel: CancelToken | None = None) -> "Book":
        """Extract an EPUB or PDF into a new book folder under books/."""
        src = Path(source).resolve()
        result = ex.extract(src, ids=ids, pages=pages, progress=progress, cancel=cancel)
        if not result.parts:
            raise ex.ExtractError(f"No text was found in {src.name}"
                                  + (" (its pages need OCR)." if result.needs_ocr else "."))
        if lang is not None and lang not in ex.BOOK_LANGS:
            raise ValueError(f"Unknown language {lang!r}. Use one of: {', '.join(ex.BOOK_LANGS)}.")
        root = root or paths.books_dir()
        root.mkdir(parents=True, exist_ok=True)
        name = _slug(title or result.title) or _slug(src.stem) or "book"
        folder = root / name
        n = 2
        while folder.exists():
            folder = root / f"{name}-{n}"
            n += 1
        (folder / "chapters").mkdir(parents=True)
        data = {
            "version": VERSION,
            "title": title or result.title,
            "author": result.author,
            "lang": lang or result.lang,
            "source": {"path": str(src), "name": src.name, "kind": result.kind, "size": src.stat().st_size,
                       "sha256": _sha256_file(src), "pages": list(pages) if pages else None,
                       "page_count": result.page_count},
            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "next": 1,
            "notes": result.notes,
            "chapters": [],
        }
        book = cls(folder, data)
        for part in result.parts:
            c = book._new_chapter(part.id, part.title, part.level)
            c.source, c.notes = part.source, list(part.notes)
            c.pages = list(part.pages) if part.pages else None
            c.needs_ocr = list(part.needs_ocr)
            book.chapters.append(c)
            _write_text(book.path(c, raw=True), part.text + "\n")
            _write_text(book.path(c), part.text + "\n")
        book._save_json()
        return book

    @classmethod
    def open(cls, folder: str | Path) -> "Book":
        folder = Path(folder)
        f = folder / BOOK_FILE
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ValueError(f"{folder} is not a book folder (it has no {BOOK_FILE}).") from exc
        except (OSError, json.JSONDecodeError) as exc:
            bak = f.with_name(BOOK_FILE + ".bak")
            if bak.is_file():
                data = json.loads(bak.read_text(encoding="utf-8"))
            else:
                raise ValueError(f"{f} cannot be read: {exc}") from exc
        if data.get("version", 0) > VERSION:
            raise ValueError(f"{f} was made by a newer Vani Studio.")
        return cls(folder, data)

    def _new_chapter(self, cid: str, title: str, level: int = 1) -> Chapter:
        n = int(self.data.get("next", 1))
        self.data["next"] = n + 1
        used = {c.id for c in self.chapters}
        base, k = cid, 2
        while cid in used:
            cid = f"{base}-{k}"
            k += 1
        stem = f"{n:03d}" + (f"_{_slug(title)}" if _slug(title) else "")
        return Chapter(cid, title, stem, level)

    def _save_json(self) -> None:
        self.data["chapters"] = [asdict(c) for c in self.chapters]
        f = self.folder / BOOK_FILE
        if f.is_file():
            shutil.copy2(f, f.with_name(BOOK_FILE + ".bak"))
        _write_text(f, json.dumps(self.data, ensure_ascii=False, indent=2) + "\n")

    # ---------- chapters
    def read(self, ch: str | Chapter, raw: bool = False) -> str:
        return self.path(ch, raw).read_text(encoding="utf-8").rstrip("\n")

    def save(self, ch: str | Chapter, text: str, status: Status | None = None) -> None:
        """Write the clean checkpoint. Your own edit puts the chapter in review; a Ready chapter
        whose text changed goes back to review too. The cleaner passes status="cleaned"."""
        c = self.chapter(ch)
        text = text.rstrip("\n")
        _write_text(self.path(c), text + "\n")
        # A page you typed in (its [Page N needs OCR] line is gone) no longer needs OCR.
        c.needs_ocr = [p for p in c.needs_ocr if f"[Page {p} needs OCR]" in text]
        if status is not None and status != "ready":
            c.status, c.ready_sha = status, None
        elif c.status == "ready":
            if c.ready_sha != text_sha(text):
                c.status, c.ready_sha = "review", None
        else:
            c.status = "review"
        self._save_json()

    def set_status(self, ch: str | Chapter, status: Status) -> None:
        if status not in STATUSES:
            raise ValueError(f"Unknown status {status!r}")
        if status == "ready":
            raise ValueError("Use mark_ready() to pass a chapter.")
        c = self.chapter(ch)
        c.status, c.ready_sha = status, None
        self._save_json()

    def keep(self, ch: str | Chapter, key: str, on: bool = True) -> None:
        """Mark one warning (by its key) Keep as is, or undo that."""
        c = self.chapter(ch)
        if on and key not in c.kept:
            c.kept.append(key)
        elif not on and key in c.kept:
            c.kept.remove(key)
        self._save_json()

    def mark_ready(self, ch: str | Chapter, open_warnings=()) -> None:
        c = self.chapter(ch)
        if open_warnings:
            raise NotReady(open_warnings)
        if c.needs_ocr:
            raise NotReady([f"page {p} needs OCR" for p in c.needs_ocr])
        c.status, c.ready_sha = "ready", text_sha(self.read(c))
        self._save_json()

    def is_ready(self, ch: str | Chapter) -> bool:
        """Ready, and the text on disk is still the text that was passed."""
        c = self.chapter(ch)
        return c.is_ready and self.path(c).is_file() and text_sha(self.read(c)) == c.ready_sha

    def split(self, ch: str | Chapter, at: int, title: str | None = None) -> Chapter:
        """Cut a chapter in two at character position `at` of its clean text."""
        c = self.chapter(ch)
        text = self.read(c)
        if not 0 < at < len(text):
            raise ValueError("Put the cursor inside the chapter to split it.")
        head, tail = text[:at].rstrip(), text[at:].lstrip()
        if not head or not tail:
            raise ValueError("Both halves need some text.")
        new_title = title or (tail.split("\n", 1)[0][:60].strip() or f"{c.title} (2)")
        new = self._new_chapter(f"{c.id}-2", new_title, c.level)
        new.source, new.pages = c.source, c.pages
        self.chapters.insert(self.chapters.index(c) + 1, new)
        _write_text(self.path(new, raw=True), tail + "\n")
        _write_text(self.path(new), tail + "\n")
        new.status = c.status if c.status != "ready" else "review"
        _write_text(self.path(c), head + "\n")
        if c.status == "ready":
            c.status, c.ready_sha = "review", None
        self._save_json()
        return new

    def merge(self, ch: str | Chapter) -> None:
        """Join a chapter with the one after it (its files stay on disk, unused)."""
        c = self.chapter(ch)
        i = self.chapters.index(c)
        if i + 1 >= len(self.chapters):
            raise ValueError("This is the last chapter; there is nothing after it to join.")
        nxt = self.chapters[i + 1]
        _write_text(self.path(c), self.read(c) + "\n\n" + self.read(nxt) + "\n")
        _write_text(self.path(c, raw=True), self.read(c, raw=True) + "\n\n" + self.read(nxt, raw=True) + "\n")
        c.needs_ocr = sorted(set(c.needs_ocr) | set(nxt.needs_ocr))
        c.kept = c.kept + [k for k in nxt.kept if k not in c.kept]
        if c.pages and nxt.pages:
            c.pages = [min(c.pages[0], nxt.pages[0]), max(c.pages[1], nxt.pages[1])]
        c.status, c.ready_sha = ("review" if "review" in (c.status, nxt.status) or "ready" in (c.status, nxt.status)
                                 else c.status), None
        del self.chapters[i + 1]
        self._save_json()

    def set_lang(self, lang: str) -> None:
        if lang not in ex.BOOK_LANGS:
            raise ValueError(f"Unknown language {lang!r}")
        self.data["lang"] = lang
        self._save_json()

    def source_changed(self) -> bool:
        """True when the source file is gone or is not the file the book was made from."""
        p = Path(self.source.get("path", ""))
        if not p.is_file():
            return True
        if p.stat().st_size != self.source.get("size"):
            return True
        return _sha256_file(p) != self.source.get("sha256")

    def summary(self) -> str:
        ready = sum(1 for c in self.chapters if c.status == "ready")
        return f"{len(self.chapters)} chapters, {ready} ready"


def list_books(root: Path | None = None) -> list[Book]:
    root = root or paths.books_dir()
    out = []
    if root.is_dir():
        for f in sorted(root.glob(f"*/{BOOK_FILE}")):
            try:
                out.append(Book.open(f.parent))
            except ValueError:
                continue
    return out


def extract_cli(source: str, pages: str | None = None, chapters: str | None = None, lang: str | None = None,
                title: str | None = None, out=print) -> int:
    """--extract: make a book folder and list its chapters."""
    try:
        page_range = ex.parse_range(pages) if pages else None
        ids = None
        if chapters:
            entries = ex.toc(source)
            ids = set()
            for piece in chapters.split(","):
                piece = piece.strip()
                if re.fullmatch(r"\d+(-\d+)?", piece):
                    a, b = ex.parse_range(piece)
                    ids |= {e.id for e in entries[a - 1:b]}
                elif piece:
                    ids.add(piece)
            if not ids:
                raise ValueError(f"--chapters {chapters} matches none of the {len(entries)} chapters.")
        paths.ensure_dirs()

        shown: set[int] = set()

        def show(pct: int, label: str = "") -> None:
            if (pct % 25 == 0 or pct == 100) and pct not in shown:
                shown.add(pct)
                out(f"  {pct:3d}%  {label}")

        book = Book.create(source, lang=lang, ids=ids, pages=page_range, title=title, progress=show)
    except (ValueError, OSError) as exc:
        out(f"Cannot extract: {exc}")
        return 1
    out(f"{book.title}  ({ex.BOOK_LANGS.get(book.lang, 'language unknown')})  ->  {book.folder}")
    for note in book.notes:
        out(f"  Note: {note}")
    for i, c in enumerate(book.chapters, 1):
        words = len(book.read(c).split())
        ocr = f"  needs OCR: pages {', '.join(map(str, c.needs_ocr))}" if c.needs_ocr else ""
        out(f"  {i:3d}. {c.title[:60]:<60} {words:>7,} words  ({c.source}){ocr}")
    return 0


__all__ = ["BOOK_FILE", "Book", "Chapter", "NotReady", "STATUSES", "extract_cli", "list_books", "text_sha"]
