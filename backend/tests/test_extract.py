import fitz
import pytest
from docx import Document as Docx

from app.services.extract import NoTextError, extract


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


def test_txt_reads_text(tmp_path):
    path = tmp_path / "note.txt"
    path.write_text("hello " * 20, encoding="utf-8")
    assert "hello" in extract(path)[0].text


def test_txt_under_50_chars_raises(tmp_path):
    path = tmp_path / "short.txt"
    path.write_text("too short", encoding="utf-8")
    with pytest.raises(NoTextError):
        extract(path)
