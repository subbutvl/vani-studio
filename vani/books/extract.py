"""Module 4.1: take the text out of an EPUB (by chapter) or a PDF (by page range).

    toc(path) -> list[TocEntry]           quick look, for the chapter / page picker
    extract_epub(path, ids=None) -> Extracted
    extract_pdf(path, pages=None) -> Extracted      pages = (first, last), 1-based, inclusive
    extract(path, ...) -> Extracted       either of the two, by file type

A Part's text is paragraphs separated by a blank line (a line break inside a paragraph is a
<br> in the EPUB, such as the two lines of a kural). The text is what the book says: numbers,
symbols and spelling are left for the cleaner (Module 4.5).

PDF pages are rebuilt from pdfium's characters, so we know where each line sits: running
headers and footers (a line near the top or bottom that repeats on many pages) and page
numbers are dropped, lines are joined into paragraphs, and an English word broken by a hyphen
at a line end is joined again. Many Tamil PDFs (old Word fonts, Ghostscript) map letters to
symbols such as $ and ', so their text cannot be read by any PDF library: such pages, and
scanned pages with no text at all, are listed in Part.needs_ocr and their text is left out.

Pure Python plus pypdfium2 (Apache-2.0 / BSD-3) and BeautifulSoup (MIT). No AI, no GPU.
"""

from __future__ import annotations

import math
import posixpath
import re
import statistics
import unicodedata
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from vani.core.cancel import CancelToken, ProgressFn, no_progress

BOOK_LANGS = {"en": "English", "ta": "Tamil", "hi": "Hindi", "sa": "Sanskrit"}


class ExtractError(ValueError):
    """The file cannot be read (not an EPUB or PDF, locked, damaged). The message is for the user."""


@dataclass(frozen=True)
class TocEntry:
    id: str            # "c001"... for an EPUB chapter, "b001"... for a PDF bookmark
    title: str
    level: int = 1     # 1 = top level
    page: int | None = None  # PDF: 1-based page the bookmark points to


@dataclass
class Part:
    id: str
    title: str
    level: int
    text: str
    source: str                       # EPUB: "Text/ch01.xhtml#sec2"; PDF: "pages 12-30"
    pages: tuple[int, int] | None = None
    needs_ocr: tuple[int, ...] = ()   # PDF pages whose text could not be read
    notes: list[str] = field(default_factory=list)

    @property
    def words(self) -> int:
        return len(self.text.split())


@dataclass
class Extracted:
    kind: Literal["epub", "pdf"]
    title: str
    author: str
    lang: str                         # en | ta | hi | sa | "" (unknown)
    parts: list[Part]
    notes: list[str] = field(default_factory=list)
    page_count: int | None = None     # PDF only

    @property
    def needs_ocr(self) -> list[int]:
        return sorted({p for part in self.parts for p in part.needs_ocr})


# ---------------------------------------------------------------- shared text helpers
_ODD_SPACES = re.compile(r"[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]")
# Soft hyphen, zero-width space, word joiner, BOM, and control characters other than tab and newline.
_INVISIBLE = re.compile(r"[\u00ad\u200b\u2060\ufeff\x00-\x08\x0b-\x1f\x7f]")


def clean_chars(text: str) -> str:
    """NFC, odd spaces to plain spaces, invisible characters out, ligatures (fi, fl) split.
    Keeps ZWJ / ZWNJ, which change how Indic conjuncts are written."""
    t = unicodedata.normalize("NFC", text)
    t = _INVISIBLE.sub("", t)
    t = _ODD_SPACES.sub(" ", t)
    t = re.sub("[\ufb00-\ufb06]", lambda m: unicodedata.normalize("NFKC", m.group()), t)
    return t


def _is_indic(c: str) -> bool:
    return "\u0900" <= c <= "\u0dff"


def guess_lang(text: str) -> str:
    """ta, hi or en from the letters used; "" when there are too few. Devanagari is taken as
    Hindi: Sanskrit looks the same, so the user picks it."""
    counts = Counter()
    for c in text[:20000]:
        if "\u0b80" <= c <= "\u0bff":
            counts["ta"] += 1
        elif "\u0900" <= c <= "\u097f":
            counts["hi"] += 1
        elif c.isascii() and c.isalpha():
            counts["en"] += 1
    if not counts or sum(counts.values()) < 20:
        return ""
    return counts.most_common(1)[0][0]


_TOKEN_STRIP = ".,;:!?\"'()[]{}“”‘’«»—–-…।॥"


def garbled_score(text: str) -> tuple[float, int]:
    """(share of Indic words that cannot be real, number of Indic words).

    A word cannot be real Unicode when it starts with a vowel sign or virama (in Unicode a
    sign always follows its letter; PDFs made with old fonts store them in the order they are
    drawn), or when ASCII symbols, digits or control characters sit inside it (letters that
    an old font maps to $ ' < & and so on)."""
    bad = total = 0
    for token in text.split():
        word = token.strip(_TOKEN_STRIP)
        if not word or not any(_is_indic(c) for c in word):
            continue
        total += 1
        first_cat = unicodedata.category(word[0])
        if first_cat in ("Mn", "Mc") or any((c.isascii() and not c.isalpha()) or ord(c) < 32
                                            or (c.isascii() and c.isalpha()) for c in word):
            bad += 1
    return (bad / total if total else 0.0), total


def is_garbled(text: str) -> bool:
    score, words = garbled_score(text)
    return words >= 5 and score > 0.15


# ---------------------------------------------------------------- EPUB
_NS = {"opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/",
       "ncx": "http://www.daisy.org/z3986/2005/ncx/", "c": "urn:oasis:names:tc:opendocument:xmlns:container"}
_BLOCKS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "pre", "dt", "dd", "figcaption",
           "div", "section", "article", "header", "footer", "aside", "caption", "address", "main", "body",
           "table", "tr", "ul", "ol", "dl", "hr"}
_DROP = {"script", "style", "nav", "img", "svg", "math", "audio", "video", "object", "head", "title",
         "iframe", "noscript", "figure"}
_LINE_BREAK = "\u2028"


@dataclass
class _EpubBook:
    zf: zipfile.ZipFile
    title: str
    author: str
    lang: str
    spine: list[str]              # zip paths, reading order
    toc: list[tuple[TocEntry, str, str]]  # (entry, zip path, fragment)
    root: str = ""                # the OPF's folder: sources are shown relative to it


def _zip_text(zf: zipfile.ZipFile, name: str) -> bytes:
    try:
        return zf.read(name)
    except KeyError as exc:
        raise ExtractError(f"The EPUB is damaged: {name} is missing.") from exc


def _xml(data: bytes, what: str) -> ET.Element:
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise ExtractError(f"The EPUB is damaged: {what} cannot be read ({exc}).") from exc


def _lang_code(value: str) -> str:
    code = (value or "").strip().lower().replace("_", "-").split("-")[0]
    return {"tam": "ta", "hin": "hi", "san": "sa", "eng": "en"}.get(code, code if code in BOOK_LANGS else "")


def _open_epub(path: Path) -> _EpubBook:
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ExtractError(f"{path.name} is not an EPUB file (it is not a zip archive).") from exc
    names = set(zf.namelist())
    if "META-INF/encryption.xml" in names:
        enc = _zip_text(zf, "META-INF/encryption.xml").decode("utf-8", "replace")
        locked = [u for u in re.findall(r'URI="([^"]+)"', enc) if not re.search(r"\.(otf|ttf|woff2?)$", u, re.I)]
        if locked:
            raise ExtractError(f"{path.name} is locked (DRM), so its text cannot be read. Use a DRM-free copy.")
    root = _xml(_zip_text(zf, "META-INF/container.xml"), "container.xml")
    rootfile = root.find(".//c:rootfile", _NS)
    if rootfile is None or not rootfile.get("full-path"):
        raise ExtractError("The EPUB is damaged: container.xml names no book.")
    opf_path = rootfile.get("full-path")
    opf_dir = posixpath.dirname(opf_path)
    opf = _xml(_zip_text(zf, opf_path), opf_path)

    def meta(tag: str) -> str:
        el = opf.find(f".//dc:{tag}", _NS)
        return " ".join((el.text or "").split()) if el is not None else ""

    manifest: dict[str, tuple[str, str, str]] = {}
    for item in opf.findall(".//opf:manifest/opf:item", _NS):
        href = posixpath.normpath(posixpath.join(opf_dir, unquote(item.get("href", ""))))
        manifest[item.get("id", "")] = (href, item.get("media-type", ""), item.get("properties", ""))
    spine_el = opf.find(".//opf:spine", _NS)
    spine = []
    for ref in (spine_el.findall("opf:itemref", _NS) if spine_el is not None else []):
        item = manifest.get(ref.get("idref", ""))
        if item and ref.get("linear", "yes") != "no" and item[0] in names:
            spine.append(item[0])
    if not spine:
        raise ExtractError(f"{path.name} has no chapters to read (its spine is empty).")

    toc: list[tuple[str, int, str]] = []  # (title, level, href with fragment, resolved)
    nav = next((h for h, _m, props in manifest.values() if "nav" in props.split() and h in names), None)
    if nav:
        toc = _nav_toc(_zip_text(zf, nav), posixpath.dirname(nav))
    if not toc and spine_el is not None and spine_el.get("toc") in manifest:
        ncx = manifest[spine_el.get("toc")][0]
        if ncx in names:
            toc = _ncx_toc(_zip_text(zf, ncx), posixpath.dirname(ncx))
    entries = []
    for i, (title, level, href) in enumerate(toc, 1):
        file, _, frag = href.partition("#")
        entries.append((TocEntry(f"c{i:03d}", title, level), file, frag))
    book = _EpubBook(zf, meta("title"), meta("creator"), _lang_code(meta("language")), spine, entries, opf_dir)
    if nav in spine and entries:
        spine.remove(nav)  # the table of contents page is not read aloud
    return book


def _nav_toc(data: bytes, base: str) -> list[tuple[str, int, str]]:
    from bs4 import BeautifulSoup  # noqa: PLC0415

    soup = BeautifulSoup(data, "html.parser")
    navs = soup.find_all("nav")
    nav = next((n for n in navs if "toc" in (n.get("epub:type") or "").split()), navs[0] if navs else None)
    out: list[tuple[str, int, str]] = []

    def walk(ol, level: int) -> None:
        for li in ol.find_all("li", recursive=False):
            a = li.find(["a", "span"], recursive=False) or li.find(["a", "span"])
            title = " ".join(a.get_text(" ").split()) if a else ""
            href = a.get("href") if a is not None and a.name == "a" else None
            if title and href:
                out.append((title, level, _resolve(base, href)))
            child = li.find(["ol", "ul"], recursive=False)
            if child:
                walk(child, level + 1)

    if nav is not None:
        top = nav.find(["ol", "ul"])
        if top is not None:
            walk(top, 1)
    return out


def _ncx_toc(data: bytes, base: str) -> list[tuple[str, int, str]]:
    root = _xml(data, "toc.ncx")
    out: list[tuple[str, int, str]] = []

    def walk(el, level: int) -> None:
        for point in el.findall("ncx:navPoint", _NS):
            label = point.find("ncx:navLabel/ncx:text", _NS)
            content = point.find("ncx:content", _NS)
            title = " ".join((label.text or "").split()) if label is not None else ""
            if title and content is not None and content.get("src"):
                out.append((title, level, _resolve(base, content.get("src"))))
            walk(point, level + 1)

    nav_map = root.find("ncx:navMap", _NS)
    if nav_map is not None:
        walk(nav_map, 1)
    return out


def _resolve(base: str, href: str) -> str:
    file, _, frag = href.partition("#")
    full = posixpath.normpath(posixpath.join(base, unquote(file))) if file else ""
    return f"{full}#{frag}" if frag else full


@dataclass
class _Block:
    text: str
    ids: list[str]
    heading: bool = False


def _html_blocks(data: bytes, notes: Counter) -> tuple[list[_Block], str]:
    """The readable blocks of one XHTML file, and its <title>."""
    from bs4 import BeautifulSoup, NavigableString, Tag  # noqa: PLC0415

    soup = BeautifulSoup(data, "html.parser")
    title = " ".join(soup.title.get_text(" ").split()) if soup.title else ""
    for tag in soup.find_all(True):
        if tag.decomposed:
            continue
        kind = (tag.get("epub:type") or "") + " " + " ".join(tag.get("role", "").split())
        alt = (tag.get("alt") or "").strip() if tag.name == "img" else ""
        if alt and len(alt) <= 2 and alt.isalpha() and tag.find_parent("figure") is None:
            tag.replace_with(alt)  # a drop capital drawn as a picture: its letter starts the word
        elif tag.name in _DROP:
            tag.decompose()
        elif "noteref" in kind or (tag.name == "sup" and tag.find("a")):
            tag.decompose()
        elif tag.name == "aside" and re.search(r"footnote|endnote|rearnote|doc-footnote|doc-endnote", kind):
            notes["footnotes"] += 1
            tag.decompose()
    for table in soup.find_all("table"):
        notes["tables"] += 1
        rows = []
        for tr in table.find_all("tr"):
            cells = [" ".join(td.get_text(" ").split()) for td in tr.find_all(["td", "th"])]
            if any(cells):
                rows.append("; ".join(c for c in cells if c))
        replacement = soup.new_tag("div")
        for row in rows:
            p = soup.new_tag("p")
            p.string = row
            replacement.append(p)
        table.replace_with(replacement)
    for br in soup.find_all("br"):
        br.replace_with(_LINE_BREAK)

    blocks: list[_Block] = []
    pending: list[str] = []

    def emit(text: str, ids: list[str], heading: bool = False) -> None:
        lines = [" ".join(ln.split()) for ln in text.split(_LINE_BREAK)]
        text = clean_chars("\n".join(ln for ln in lines if ln))
        if text:
            blocks.append(_Block(text, pending + ids, heading))
            pending.clear()
        else:
            pending.extend(ids)

    def walk(node) -> None:
        loose = []
        for child in node.children:
            if isinstance(child, NavigableString):
                if type(child) is NavigableString and child.strip():
                    loose.append(str(child))
                continue
            if not isinstance(child, Tag):
                continue
            if child.get("id"):
                pending.append(child["id"])
            if child.name in _BLOCKS:
                if loose:
                    emit(" ".join(loose), [])
                    loose = []
                if child.find(_BLOCKS):
                    walk(child)
                else:
                    ids = [t["id"] for t in child.find_all(id=True)]
                    emit(child.get_text(), ids, heading=child.name in ("h1", "h2", "h3", "h4", "h5", "h6"))
            else:
                loose.append(child.get_text())
                pending.extend(t["id"] for t in child.find_all(id=True))
        if loose:
            emit(" ".join(loose), [])

    walk(soup.body or soup)
    return blocks, title


def _epub_parts(book: _EpubBook, ids: set[str] | None, progress: ProgressFn,
                cancel: CancelToken | None) -> tuple[list[Part], list[str]]:
    notes: Counter = Counter()
    docs: list[tuple[str, list[_Block], str]] = []
    for i, name in enumerate(book.spine):
        if cancel is not None:
            cancel.check()
        progress(int(80 * i / len(book.spine)), f"Reading {posixpath.basename(name)}")
        blocks, title = _html_blocks(book.zf.read(name), notes)
        docs.append((name, blocks, title))
    index = {name: n for n, (name, _b, _t) in enumerate(docs)}

    # Where each chapter starts: (spine position, block position).
    starts: list[tuple[tuple[int, int], TocEntry, str]] = []
    for entry, file, frag in book.toc:
        if file not in index:
            continue
        d = index[file]
        b = 0
        if frag:
            b = next((k for k, blk in enumerate(docs[d][1]) if frag in blk.ids), 0)
        starts.append(((d, b), entry, f"{posixpath.relpath(file, book.root or '.')}"
                                       + (f"#{frag}" if frag else "")))
    if not starts:  # no table of contents: one part per file
        for d, (name, blocks, title) in enumerate(docs):
            head = next((b.text for b in blocks if b.heading), "") or title or posixpath.basename(name)
            starts.append(((d, 0), TocEntry(f"c{d + 1:03d}", head.split("\n")[0][:80], 1),
                           posixpath.basename(name)))
    starts.sort(key=lambda s: s[0])

    flat: list[tuple[int, int, _Block]] = [(d, b, blk) for d, (_n, blocks, _t) in enumerate(docs)
                                          for b, blk in enumerate(blocks)]

    def text_between(a: tuple[int, int], z: tuple[int, int] | None) -> str:
        return "\n\n".join(blk.text for d, b, blk in flat if (d, b) >= a and (z is None or (d, b) < z))

    parts: list[Part] = []
    front = text_between((0, 0), starts[0][0])
    if front.strip() and (ids is None or "front" in ids):
        parts.append(Part("front", "Front matter", 1, front, posixpath.basename(book.spine[0])))
    for k, (pos, entry, src) in enumerate(starts):
        if ids is not None and entry.id not in ids:
            continue
        nxt = starts[k + 1][0] if k + 1 < len(starts) else None
        text = text_between(pos, nxt)
        if text.strip():
            parts.append(Part(entry.id, entry.title, entry.level, text, src))
    out_notes = []
    if notes["footnotes"]:
        out_notes.append(f"{notes['footnotes']} footnotes were left out.")
    if notes["tables"]:
        out_notes.append(f"{notes['tables']} tables are read row by row; check them in the editor.")
    return parts, out_notes


def extract_epub(path: str | Path, ids: list[str] | set[str] | None = None,
                 progress: ProgressFn = no_progress, cancel: CancelToken | None = None) -> Extracted:
    """Every chapter of an EPUB (ids = TocEntry ids from toc() to take only some; "front" is the
    text before the first chapter, such as the title page)."""
    path = Path(path)
    book = _open_epub(path)
    try:
        parts, notes = _epub_parts(book, set(ids) if ids is not None else None, progress, cancel)
    finally:
        book.zf.close()
    lang = book.lang or guess_lang(" ".join(p.text[:2000] for p in parts[:5]))
    progress(100, f"{len(parts)} chapter{'s' if len(parts) != 1 else ''}")
    return Extracted("epub", book.title or path.stem, book.author, lang, parts, notes)


# ---------------------------------------------------------------- PDF
@dataclass
class _Line:
    text: str
    page: int          # 1-based
    top: float
    bottom: float
    left: float
    right: float
    height: float      # font size (median over the line's letters)


def _open_pdf(path: Path):
    import pypdfium2 as pdfium  # noqa: PLC0415

    try:
        return pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as exc:
        msg = str(exc)
        if "password" in msg.lower():
            raise ExtractError(f"{path.name} is protected by a password. Open it in a PDF reader, "
                               "save a copy without the password, and use that.") from exc
        raise ExtractError(f"{path.name} cannot be read as a PDF ({msg}).") from exc


def _page_lines(page, page_no: int) -> list[_Line]:
    """The lines of one page in reading order, from pdfium's characters.

    Some PDFs draw a Tamil pulli or a vowel sign as its own small glyph, and map that glyph to
    the whole letter again (த் then a tiny த்): such a small copy over the letter it repeats is
    dropped, with the space pdfium invented after it."""
    import pypdfium2.raw as raw  # noqa: PLC0415

    tp = page.get_textpage()
    try:
        n = tp.count_chars()
        rows: list[list[tuple]] = [[]]  # (char, left, bottom, right, top, generated, loose left, loose right)
        sizes: list[list[float]] = [[]]
        for i in range(n):
            u = raw.FPDFText_GetUnicode(tp, i)
            c = chr(u) if u else ""
            if c in ("\r", "\n"):
                if c == "\n":
                    rows.append([])
                    sizes.append([])
                continue
            if not c:
                continue
            left, bottom, right, top = tp.get_charbox(i)
            l_left, _b, l_right, _t = tp.get_charbox(i, loose=True)  # by advance width, for word gaps
            gen = raw.FPDFText_IsGenerated(tp, i) == 1
            if not c.isspace() and not gen:
                sizes[-1].append(raw.FPDFText_GetFontSize(tp, i))
            rows[-1].append((c, left, bottom, right, top, gen, l_left, l_right))
    finally:
        tp.close()
    glyphs: list[tuple[float, float, float, float]] | None = None
    lines = []
    for row, size in zip(rows, sizes):
        letters = [r for r in row if not r[0].isspace() and r[4] > r[2]]
        if not letters:
            continue
        h = statistics.median(r[4] - r[2] for r in letters)
        font = statistics.median(size) if size else 0.0
        if any(r[5] and r[0].isspace() for r in row) and any(_is_indic(r[0]) for r in letters):
            if glyphs is None:
                glyphs = [o.get_bounds() for o in page.get_objects(filter=(raw.FPDF_PAGEOBJ_TEXT,), max_depth=2)]
            row = _drop_false_spaces(row, glyphs, font if font > 0 else h)
        kept: list[tuple] = []
        boxes: dict[str, list[tuple[float, float, float, float]]] = {}
        i = 0
        while i < len(row):
            c, left, bottom, right, top = row[i][:5]
            if not c.isspace() and any(_overlap((left, bottom, right, top), b) > 0.6 for b in boxes.get(c, ())):
                i += 1  # the same letter drawn twice in the same place (fake bold)
                continue
            tiny = _is_indic(c) and unicodedata.category(c) == "Lo" and (top - bottom) < 0.45 * h
            if tiny:
                j = i + 1
                while j < len(row) and unicodedata.category(row[j][0]) in ("Mn", "Mc"):
                    j += 1
                run = "".join(r[0] for r in row[i:j])
                mid = (left + right) / 2
                for k in range(len(kept)):
                    kc = kept[k]
                    if kc[1] - 1 <= mid <= kc[3] + 1 and "".join(x[0] for x in kept[k:k + len(run)]) == run:
                        i = j
                        if i < len(row) and row[i][5] and row[i][0].isspace():
                            i += 1  # the invented space after the copy
                        break
                else:
                    kept.extend(row[i:j])
                    i = j
                continue
            prev = kept[-1] if kept else None
            if (prev is not None and not prev[0].isspace() and not c.isspace() and not _is_indic(c)
                    and not _is_indic(prev[0]) and row[i][6] - prev[7] > 0.15 * (font if font > 0 else h)):
                kept.append((" ", prev[3], bottom, left, top, True, prev[7], row[i][6]))  # a space the PDF left out
            kept.append(row[i])
            boxes.setdefault(c, []).append((left, bottom, right, top))
            i += 1
        text = clean_chars("".join(r[0] for r in kept))
        text = _SPACE_BEFORE_MARK.sub(r"\1", " ".join(text.split()))
        if not text:
            continue
        lines.append(_Line(text, page_no, max(r[4] for r in letters), min(r[2] for r in letters),
                           min(r[1] for r in letters), max(r[3] for r in letters), font if font > 0 else h))
    return lines


def _drop_false_spaces(row, glyphs, font: float):
    """pdfium invents a space wherever the next character is not where it expected it. Tamil
    vowel signs drawn as separate glyphs (கொ = ெ க ா) fool it, so it puts spaces inside words
    (எழுத்தெ ல்லாம்). Keep an invented space only where the page really has a gap before the
    next character: the glyphs on the line, joined where they touch, start a new run there."""
    letters = [r for r in row if not r[0].isspace() and r[4] > r[2]]
    lo, hi = min(r[2] for r in letters), max(r[4] for r in letters)
    tol = 0.12 * font
    spans = sorted((g[0], g[2]) for g in glyphs if g[1] < hi and g[3] > lo and g[2] > g[0])
    runs: list[list[float]] = []
    for a, b in spans:
        if runs and a <= runs[-1][1] + tol:
            runs[-1][1] = max(runs[-1][1], b)
        else:
            runs.append([a, b])
    out = []
    for k, r in enumerate(row):
        if r[5] and r[0].isspace():
            j = next((m for m in range(k + 1, len(row)) if not row[m][0].isspace()), None)
            if j is not None and _is_indic(row[j][0]):
                cluster = [row[j]]  # the letter and its signs: a sign such as ெ is drawn left of it
                for m in range(j + 1, len(row)):
                    if unicodedata.category(row[m][0]) not in ("Mn", "Mc"):
                        break
                    cluster.append(row[m])
                x = min(c[1] for c in cluster if c[3] > c[1]) if any(c[3] > c[1] for c in cluster) else row[j][1]
                run = next((ru for ru in runs if ru[0] - tol <= x <= ru[1]), None)
                if run is not None and run[0] < x - tol:
                    continue  # the next letter touches the one before it: same word
        out.append(r)
    return out


def _overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    """Intersection over union of two boxes (left, bottom, right, top)."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


_SPACE_BEFORE_MARK = re.compile(r" +([.,;:!?)\]\u0964\u0965])")  # "வைகை ." -> "வைகை."
_PAGE_NO = re.compile(r"^[\W_]*(?:page|பக்கம்|पृष्ठ)?\s*[#ivxlcdm]+(?:\s*(?:/|of)\s*#)?[\W_]*$", re.I)


def _key(text: str) -> str:
    t = re.sub(r"[0-9०-९௦-௯]+", "#", text.lower())
    return " ".join(t.split())


def _strip_running(pages: list[tuple[int, float, list[_Line]]]) -> int:
    """Drop running headers, footers and page numbers in place. Returns how many lines went."""
    def band(line: _Line, height: float) -> bool:
        return line.top > height * 0.92 or line.bottom < height * 0.08

    seen: Counter = Counter()
    for _no, height, lines in pages:
        seen.update({_key(ln.text) for ln in lines if band(ln, height)})
    need = max(2, math.ceil(0.4 * len(pages)))
    removed = 0
    for _no, height, lines in pages:
        keep = []
        for ln in lines:
            k = _key(ln.text)
            if band(ln, height) and ((len(pages) >= 2 and seen[k] >= need) or _PAGE_NO.match(k)):
                removed += 1
            else:
                keep.append(ln)
        lines[:] = keep
    return removed


_END = tuple(".!?।॥:;\"”’)]")


def _paragraphs(lines: list[_Line]) -> str:
    """Join lines into paragraphs: a new one starts after a large gap, at an indented line,
    after a short line that ends a sentence, and around a line in bigger type (a heading)."""
    if not lines:
        return ""
    h = statistics.median(ln.height for ln in lines)
    left = statistics.median(ln.left for ln in lines)
    right = statistics.median(ln.right for ln in lines)
    gaps = [a.bottom - b.bottom for a, b in zip(lines, lines[1:]) if a.page == b.page and 0 < a.bottom - b.bottom < 4 * h]
    gap = statistics.median(gaps) if gaps else 1.4 * h
    paras: list[str] = []
    cur = ""
    prev: _Line | None = None
    for ln in lines:
        big = ln.height > 1.3 * h
        if prev is None:
            new = True
        else:
            prev_big = prev.height > 1.3 * h
            ends = prev.text.endswith(_END)
            short = prev.right < right - 4 * h
            indent = ln.left > left + 1.5 * h
            if prev.page == ln.page:
                # pdfium may have merged two lines (a hyphenated word): measure the step at both edges
                step = min(prev.bottom - ln.bottom, prev.top - ln.top)
                new = (step > 1.6 * gap) or indent or (short and ends) or big != prev_big
            else:
                new = (ends and (indent or short)) or big != prev_big
        if new:
            if cur:
                paras.append(cur)
            cur = ln.text
        elif cur.endswith("-") and len(cur) > 1 and cur[-2].isascii() and cur[-2].isalpha() and ln.text[:1].islower():
            cur = cur[:-1] + ln.text
        else:
            cur = f"{cur} {ln.text}"
        prev = ln
    if cur:
        paras.append(cur)
    return "\n\n".join(paras)


def _pdf_bookmarks(doc) -> list[TocEntry]:
    out = []
    try:
        for bm in doc.get_toc():
            dest = bm.get_dest()
            idx = dest.get_index() if dest is not None else None
            title = " ".join((bm.get_title() or "").split())
            if title and idx is not None:
                out.append(TocEntry(f"b{len(out) + 1:03d}", title, bm.level + 1, idx + 1))
    except Exception:  # noqa: BLE001 - a broken outline is no reason to refuse the book
        return []
    return out


def pdf_page_count(path: str | Path) -> int:
    doc = _open_pdf(Path(path))
    try:
        return len(doc)
    finally:
        doc.close()


def extract_pdf(path: str | Path, pages: tuple[int, int] | None = None,
                progress: ProgressFn = no_progress, cancel: CancelToken | None = None) -> Extracted:
    """The text of pages first..last (1-based, inclusive; None = all). The PDF's bookmarks split
    it into parts at page boundaries; without bookmarks the range is one part."""
    import pypdfium2.raw as raw  # noqa: PLC0415

    path = Path(path)
    doc = _open_pdf(path)
    try:
        count = len(doc)
        if count == 0:
            raise ExtractError(f"{path.name} has no pages.")
        first, last = pages or (1, count)
        if not (1 <= first <= last <= count):
            raise ExtractError(f"Pages {first}-{last} are outside this PDF, which has {count} pages.")
        meta = doc.get_metadata_dict()
        bookmarks = [b for b in _pdf_bookmarks(doc) if first <= (b.page or 0) <= last]
        page_data: list[tuple[int, float, list[_Line]]] = []
        ocr: list[int] = []
        sample: list[str] = []  # for the language: garbled Tamil pages still show Tamil letters
        for no in range(first, last + 1):
            if cancel is not None:
                cancel.check()
            progress(int(90 * (no - first) / (last - first + 1)), f"Reading page {no} of {last}")
            page = doc[no - 1]
            try:
                lines = _page_lines(page, no)
                text = " ".join(ln.text for ln in lines)
                if len(sample) < 30:
                    sample.append(text[:2000])
                letters = sum(1 for c in text if not c.isspace())
                if letters < 20:
                    if any(True for _ in page.get_objects(filter=(raw.FPDF_PAGEOBJ_IMAGE,), max_depth=2)):
                        ocr.append(no)  # a scanned page: a picture of text
                elif is_garbled(text):
                    ocr.append(no)
                    lines = []
                page_data.append((no, page.get_height(), lines))
            finally:
                page.close()
    finally:
        doc.close()
    removed = _strip_running(page_data)

    # Parts: one per bookmark in the range (by page), or the whole range.
    cuts = sorted({b.page for b in bookmarks if b.page})
    if not cuts or cuts[0] != first:
        cuts = [first] + cuts
    titles = {}
    for b in bookmarks:
        titles.setdefault(b.page, b)
    parts = []
    for k, start in enumerate(cuts):
        end = cuts[k + 1] - 1 if k + 1 < len(cuts) else last
        lines = [ln for no, _h, lns in page_data if start <= no <= end for ln in lns]
        need = tuple(p for p in ocr if start <= p <= end)
        text = _paragraphs(lines)
        if need:
            marks = "\n\n".join(f"[Page {p} needs OCR]" for p in need)
            text = f"{text}\n\n{marks}" if text else marks
        if not text.strip():
            continue
        bm = titles.get(start)
        pid = bm.id if bm else f"p{start:04d}"
        title = bm.title if bm else (f"Pages {start}-{end}" if end > start else f"Page {start}")
        parts.append(Part(pid, title, bm.level if bm else 1, text, f"pages {start}-{end}", (start, end), need))
    notes = []
    if removed:
        notes.append(f"{removed} running header, footer and page-number lines were removed.")
    if ocr:
        notes.append(f"{len(ocr)} pages have no readable text (scanned, or an old Tamil font): "
                     f"{_ranges(ocr)}. They need OCR.")
    progress(100, f"{len(parts)} part{'s' if len(parts) != 1 else ''}")
    title = (meta.get("Title") or "").strip()
    if not title or re.match(r"(?i)microsoft (word|powerpoint)|untitled|\S+\.(docx?|odt|rtf|txt|html?|xhtml)$", title):
        title = path.stem  # "Microsoft Word - pm0001forpdf" is the tool, not the book
    return Extracted("pdf", title, (meta.get("Author") or "").strip(), guess_lang(" ".join(sample)), parts, notes, count)


def _ranges(pages: list[int]) -> str:
    out, start, prev = [], None, None
    for p in pages + [None]:
        if start is None:
            start = prev = p
        elif p is not None and p == prev + 1:
            prev = p
        else:
            out.append(f"{start}" if start == prev else f"{start}-{prev}")
            start = prev = p
    return ", ".join(out)


# ---------------------------------------------------------------- either
def kind_of(path: str | Path) -> Literal["epub", "pdf"]:
    p = Path(path)
    if not p.is_file():
        raise ExtractError(f"There is no file at {p}.")
    with open(p, "rb") as f:
        head = f.read(5)
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"PK"):
        return "epub"
    raise ExtractError(f"{p.name} is neither an EPUB nor a PDF.")


def toc(path: str | Path) -> list[TocEntry]:
    """An EPUB's chapters, or a PDF's bookmarks (with their pages)."""
    p = Path(path)
    if kind_of(p) == "pdf":
        doc = _open_pdf(p)
        try:
            return _pdf_bookmarks(doc)
        finally:
            doc.close()
    book = _open_epub(p)
    book.zf.close()
    return [entry for entry, _f, _frag in book.toc]


def extract(path: str | Path, ids=None, pages: tuple[int, int] | None = None,
            progress: ProgressFn = no_progress, cancel: CancelToken | None = None) -> Extracted:
    if kind_of(path) == "pdf":
        return extract_pdf(path, pages, progress, cancel)
    return extract_epub(path, ids, progress, cancel)


def parse_range(text: str) -> tuple[int, int]:
    """'12-80' or '7' -> (12, 80) / (7, 7)."""
    m = re.fullmatch(r"\s*(\d+)\s*(?:[-–]\s*(\d+))?\s*", text or "")
    if not m:
        raise ValueError(f"Not a page range: {text!r} (use 12-80)")
    a, b = int(m.group(1)), int(m.group(2) or m.group(1))
    if a < 1 or b < a:
        raise ValueError(f"Not a page range: {text!r}")
    return a, b


__all__ = ["BOOK_LANGS", "ExtractError", "Extracted", "Part", "TocEntry", "clean_chars", "extract",
           "extract_epub", "extract_pdf", "garbled_score", "guess_lang", "is_garbled", "kind_of",
           "parse_range", "pdf_page_count", "toc"]

