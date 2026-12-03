"""Module 4.1: EPUB and PDF extraction. The books are made here (zipfile, Qt's QPdfWriter); the
one Tamil PDF in tests/data was printed by Edge from tests/data/tamil_unicode.html with the
Noto Serif Tamil font, because Qt's own PDFs garble Tamil (which is what the OCR test needs)."""

import zipfile
from pathlib import Path

import pytest

from vani.books import extract as ex

DATA = Path(__file__).parent / "data"
FONTS = Path(__file__).resolve().parents[1] / "assets" / "fonts"

CONTAINER = """<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""

CH1 = """<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>One</title><style>p{}</style></head><body>
<h1 id="top">அறத்துப்பால்</h1>
<p>அகர முதல எழுத்தெல்லாம் ஆதி<br/>
   பகவன் முதற்றே உலகு.<a epub:type="noteref" href="#n1">1</a></p>
<p><img src="m.png" alt="M"/>r. Bennet came<sup><a href="#n2">2</a></sup> home.</p>
<figure><img src="pic.png" alt="A long picture caption that is not read"/><figcaption>Fig</figcaption></figure>
<table><tr><th>Word</th><th>Meaning</th></tr><tr><td>அறம்</td><td>virtue</td></tr></table>
<aside epub:type="footnote" id="n1"><p>This footnote is left out.</p></aside>
</body></html>"""

CH2 = """<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>Two</title></head><body>
<section id="s1"><h2>இல்லறவியல்</h2><p>First section text.</p></section>
<div id="s2"><h2>Second</h2><p>Second section text.</p><p>More of it.</p></div>
</body></html>"""


def make_epub(path: Path, nav: bool = True, ncx: bool = False, lang: str = "ta", drm: bool = False) -> Path:
    manifest = ['<item id="c1" href="Text/ch1.xhtml" media-type="application/xhtml+xml"/>',
                '<item id="c2" href="Text/ch2.xhtml" media-type="application/xhtml+xml"/>']
    if nav:
        manifest.append('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>')
    if ncx:
        manifest.append('<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')
    spine_toc = ' toc="ncx"' if ncx else ""
    opf = f"""<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>திருக்குறள்</dc:title>
<dc:creator>திருவள்ளுவர்</dc:creator><dc:language>{lang}</dc:language></metadata>
<manifest>{''.join(manifest)}</manifest><spine{spine_toc}>{'<itemref idref="nav"/>' if nav else ''}
<itemref idref="c1"/><itemref idref="c2"/></spine></package>"""
    navdoc = """<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body>
<nav epub:type="toc"><ol><li><a href="Text/ch1.xhtml">அறத்துப்பால்</a>
<ol><li><a href="Text/ch2.xhtml#s1">இல்லறவியல்</a></li><li><a href="Text/ch2.xhtml#s2">Second</a></li></ol></li></ol></nav>
</body></html>"""
    ncxdoc = """<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>
<navPoint id="a"><navLabel><text>Chapter one</text></navLabel><content src="Text/ch1.xhtml"/></navPoint>
<navPoint id="b"><navLabel><text>Chapter two</text></navLabel><content src="Text/ch2.xhtml"/></navPoint>
</navMap></ncx>"""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        if drm:
            z.writestr("META-INF/encryption.xml", '<encryption><EncryptedData><CipherData>'
                                                  '<CipherReference URI="OEBPS/Text/ch1.xhtml"/></CipherData>'
                                                  '</EncryptedData></encryption>')
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/Text/ch1.xhtml", CH1)
        z.writestr("OEBPS/Text/ch2.xhtml", CH2)
        if nav:
            z.writestr("OEBPS/nav.xhtml", navdoc)
        if ncx:
            z.writestr("OEBPS/toc.ncx", ncxdoc)
    return path


def test_epub3_chapter_tree(tmp_path):
    book = make_epub(tmp_path / "kural.epub")
    entries = ex.toc(book)
    assert [(e.id, e.title, e.level) for e in entries] == [
        ("c001", "அறத்துப்பால்", 1), ("c002", "இல்லறவியல்", 2), ("c003", "Second", 2)]
    got = ex.extract(book)
    assert (got.kind, got.title, got.author, got.lang) == ("epub", "திருக்குறள்", "திருவள்ளுவர்", "ta")
    assert [p.id for p in got.parts] == ["c001", "c002", "c003"]
    one = got.parts[0].text
    # A <br/> is a line break inside the paragraph; source line breaks are only spaces.
    assert "அகர முதல எழுத்தெல்லாம் ஆதி\nபகவன் முதற்றே உலகு." in one
    assert "Mr. Bennet came home." in one          # drop capital kept, footnote markers gone
    assert "footnote" not in one and "Fig" not in one and "long picture" not in one
    assert "Word; Meaning\n\nஅறம்; virtue" in one  # a table, row by row
    assert got.parts[1].text == "இல்லறவியல்\n\nFirst section text."
    assert got.parts[2].text == "Second\n\nSecond section text.\n\nMore of it."
    assert got.parts[2].source == "Text/ch2.xhtml#s2"
    assert any("footnote" in n for n in got.notes) and any("table" in n for n in got.notes)
    only = ex.extract(book, ids=["c003"])
    assert [p.id for p in only.parts] == ["c003"]


def test_epub2_ncx_and_no_toc(tmp_path):
    got = ex.extract(make_epub(tmp_path / "ncx.epub", nav=False, ncx=True, lang="en-GB"))
    assert [p.title for p in got.parts] == ["Chapter one", "Chapter two"] and got.lang == "en"
    plain = ex.extract(make_epub(tmp_path / "none.epub", nav=False, lang=""))
    assert [p.title for p in plain.parts] == ["அறத்துப்பால்", "இல்லறவியல்"]


def test_refuses_what_it_cannot_read(tmp_path):
    with pytest.raises(ex.ExtractError, match="DRM"):
        ex.extract(make_epub(tmp_path / "locked.epub", drm=True))
    junk = tmp_path / "junk.epub"
    junk.write_bytes(b"PK\x03\x04 not really")
    with pytest.raises(ex.ExtractError, match="not an EPUB"):
        ex.extract(junk)
    text = tmp_path / "notes.txt"
    text.write_text("hello", encoding="utf-8")
    with pytest.raises(ex.ExtractError, match="neither"):
        ex.extract(text)
    with pytest.raises(ex.ExtractError, match="no file"):
        ex.extract(tmp_path / "missing.pdf")


# ---------------------------------------------------------------- PDF
BODY = [
    ["Chapter One", "", "It was a quiet morning in the village and the river ran slow and wide past the old temple",
     "steps, where the priest sat every day with his long palm-leaf book of songs. Nobody knew when he",
     "had first come. The chil-", "dren said he was older than the banyan tree.",
     "    A new paragraph starts here with an indent and keeps going for a while so that it",
     "wraps onto a second line."],
]


def make_pdf(path: Path, pages: list[list[str]], header: str | None = "THE QUIET RIVER",
             numbers: bool = True, image_page: int | None = None, tamil: bool = False) -> Path:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QFont, QFontDatabase, QImage, QPageSize, QPainter, QPdfWriter

    family = "Arial"
    if tamil:
        fid = QFontDatabase.addApplicationFont(str(FONTS / "Noto_Serif_Tamil/static/NotoSerifTamil-Regular.ttf"))
        family = QFontDatabase.applicationFontFamilies(fid)[0]
    w = QPdfWriter(str(path))
    w.setPageSize(QPageSize(QPageSize.PageSizeId.A5))
    w.setResolution(72)
    p = QPainter(w)
    for n, lines in enumerate(pages, 1):
        if n > 1:
            w.newPage()
        if n == image_page:
            img = QImage(300, 400, QImage.Format.Format_RGB32)
            img.fill(Qt.GlobalColor.gray)
            p.drawImage(QRectF(40, 60, 300, 400), img)
            continue
        small = QFont(family)
        small.setPointSize(8)
        p.setFont(small)
        if header:
            p.drawText(QRectF(20, 12, 380, 14), Qt.AlignmentFlag.AlignCenter, header)
        if numbers:
            p.drawText(QRectF(20, 570, 380, 14), Qt.AlignmentFlag.AlignCenter, f"- {n} -")
        y = 70
        for line in lines:
            f = QFont(family)
            f.setPointSize(18 if line.startswith("Chapter") else 10)
            p.setFont(f)
            if line:
                x = 20
                if line.startswith("    "):
                    x, line = 40, line.strip()
                p.drawText(x, y, line)
            y += 26 if line.startswith("Chapter") else 14
    p.end()
    return path


def test_pdf_lines_headers_and_paragraphs(qapp, tmp_path):
    pdf = make_pdf(tmp_path / "river.pdf", BODY * 4)
    got = ex.extract(pdf)
    assert got.kind == "pdf" and got.page_count == 4 and got.lang == "en" and got.title == "river"
    assert len(got.parts) == 1 and got.parts[0].title == "Pages 1-4" and got.parts[0].pages == (1, 4)
    text = got.parts[0].text
    assert "QUIET RIVER" not in text and "- 2 -" not in text      # header and page numbers gone
    paras = text.split("\n\n")
    assert paras[0] == "Chapter One"                                # a heading is its own paragraph
    assert paras[1].startswith("It was a quiet morning") and "temple steps, where" in paras[1]
    assert "The children said" in paras[1]                          # chil- / dren joined
    assert paras[2].startswith("A new paragraph") and paras[2].endswith("second line.")
    assert any("running header" in n for n in got.notes)

    part = ex.extract(pdf, pages=(2, 3))
    assert part.parts[0].title == "Pages 2-3" and part.parts[0].text.count("Chapter One") == 2
    with pytest.raises(ex.ExtractError, match="outside"):
        ex.extract(pdf, pages=(3, 9))


def test_pdf_bookmarks_split_parts(qapp, tmp_path, monkeypatch):
    pdf = make_pdf(tmp_path / "marks.pdf", BODY * 5)
    marks = [ex.TocEntry("b001", "Part one", 1, 1), ex.TocEntry("b002", "Part two", 1, 3),
             ex.TocEntry("b003", "Outside", 1, 9)]
    monkeypatch.setattr(ex, "_pdf_bookmarks", lambda doc: marks)
    got = ex.extract(pdf)
    assert [(p.id, p.title, p.pages) for p in got.parts] == [("b001", "Part one", (1, 2)), ("b002", "Part two", (3, 5))]
    mid = ex.extract(pdf, pages=(2, 4))
    assert [(p.title, p.pages) for p in mid.parts] == [("Page 2", (2, 2)), ("Part two", (3, 4))]


def test_tamil_unicode_pdf_reads_clean():
    got = ex.extract(DATA / "tamil_unicode.pdf")
    assert got.lang == "ta" and not got.needs_ocr
    text = got.parts[0].text
    # pdfium invents spaces inside Tamil words drawn with split vowel signs; they are dropped.
    assert text.startswith("முதல் அதிகாரம்\n\nஅகர முதல எழுத்தெல்லாம் ஆதி பகவன் முதற்றே உலகு.")
    assert "கொண்டு போனார், சொல்லுங்கள், மௌனம், கௌரவம், பெண், தேன், வைகை." in text
    assert text.endswith("இது இரண்டாம் பத்தி.")


def test_garbled_and_scanned_pages_need_ocr(qapp, tmp_path):
    tamil = [["அகர முதல எழுத்தெல்லாம் ஆதி பகவன் முதற்றே உலகு", "கற்றதனால் ஆய பயனென்கொல் வாலறிவன்",
              "நற்றாள் தொழாஅர் எனின் இது ஒரு சோதனை வரி"]] * 2
    pdf = make_pdf(tmp_path / "qt_tamil.pdf", tamil + BODY + [[]], tamil=True, image_page=4, header=None)
    got = ex.extract(pdf)  # Qt maps Tamil ligatures to control codes: unreadable, like old fonts
    assert got.needs_ocr == [1, 2, 4]
    text = got.parts[0].text
    assert "[Page 1 needs OCR]" in text and "[Page 4 needs OCR]" in text and "Chapter One" in text
    assert "ஆதி" not in text and any("need OCR" in n for n in got.notes)


def test_garbled_score_on_old_tamil_fonts():
    old = "ஏாி$ உழாஅ' உழவ' :யஎ$< வாாி வள&$றி கா. ெக8பIஉ ெக7டா'0 சா'வா1ம றா&ேக"
    score, words = ex.garbled_score(old)
    assert words >= 8 and score > 0.5 and ex.is_garbled(old)
    good = "அகர முதல எழுத்தெல்லாம் ஆதி பகவன் முதற்றே உலகு. கொண்டு போனார், (சொல்லுங்கள்)."
    assert ex.garbled_score(good) == (0.0, 10) and not ex.is_garbled(good)
    assert not ex.is_garbled("Plain English text has no Indic words at all.")


def test_helpers():
    assert ex.parse_range("12-80") == (12, 80) and ex.parse_range(" 7 ") == (7, 7)
    for bad in ("", "0-3", "9-2", "a-b"):
        with pytest.raises(ValueError):
            ex.parse_range(bad)
    assert ex.clean_chars("ﬁne co­op​\x07") == "fine coop"
    assert ex.clean_chars("க‍ஷ") == "க‍ஷ"  # ZWJ stays
    assert ex.guess_lang("नमस्ते दुनिया, यह एक परीक्षण वाक्य है") == "hi" and ex.guess_lang("12") == ""
