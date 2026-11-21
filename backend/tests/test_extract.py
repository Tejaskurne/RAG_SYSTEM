import zipfile

import fitz
import pytest
from docx import Document as Docx

from app.config import settings
from app.services import extract as extract_module
from app.services.chunk import iter_chunks
from app.services.extract import (
    NoTextError,
    Page,
    TooBigError,
    extract,
    iter_pages,
)


def make_pdf(tmp_path, pages):
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=8)
    path = tmp_path / "doc.pdf"
    doc.save(path)
    doc.close()
    return path


def make_blank_pdf(tmp_path):
    doc = fitz.open()
    doc.new_page()
    path = tmp_path / "blank.pdf"
    doc.save(path)
    doc.close()
    return path


def test_pdf_keeps_page_numbers(tmp_path):
    pages = extract(make_pdf(tmp_path, ["first page " * 20, "second page " * 20]))
    assert [p.page for p in pages] == [1, 2]
    assert "first" in pages[0].text


def test_textless_pdf_raises(tmp_path):
    with pytest.raises(NoTextError, match="no extractable text"):
        extract(make_blank_pdf(tmp_path))


def test_docx_paragraphs(tmp_path):
    doc = Docx()
    doc.add_paragraph("alpha " * 20)
    doc.add_paragraph("")
    doc.add_paragraph("beta " * 20)
    path = tmp_path / "doc.docx"
    doc.save(path)

    pages = extract(path)
    assert pages[0].page is None
    assert "alpha" in pages[0].text
    assert "beta" in pages[0].text


def test_docx_that_expands_too_far_is_rejected(tmp_path, monkeypatch):
    path = tmp_path / "bomb.docx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"x" * 4096)
    monkeypatch.setattr(extract_module, "DOCX_EXPANDED_LIMIT", 1024)

    with pytest.raises(ValueError, match="expands beyond"):
        extract(path)


def test_txt_reads_text(tmp_path):
    path = tmp_path / "note.txt"
    path.write_text("hello " * 20, encoding="utf-8")
    assert "hello" in extract(path)[0].text


def test_txt_under_50_chars_raises(tmp_path):
    path = tmp_path / "short.txt"
    path.write_text("too short", encoding="utf-8")
    with pytest.raises(NoTextError):
        extract(path)


def test_txt_character_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "max_doc_chars", 100)
    path = tmp_path / "big.txt"
    path.write_text("word " * 500, encoding="utf-8")

    with pytest.raises(TooBigError):
        list(iter_pages(path))


def test_pdf_page_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "max_doc_pages", 2)
    path = make_pdf(tmp_path, ["one " * 20, "two " * 20, "three " * 20])

    with pytest.raises(TooBigError):
        list(iter_pages(path))


def test_iter_chunks_keeps_running_index():
    chunks = list(iter_chunks([Page(1, "one. two."), Page(2, "three. four.")]))

    assert [c.idx for c in chunks] == list(range(len(chunks)))
    assert {c.page for c in chunks} == {1, 2}
