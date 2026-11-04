import zipfile
from dataclasses import dataclass
from pathlib import Path

import fitz
from docx import Document as Docx

DOCX_EXPANDED_LIMIT = 200 * 1024 * 1024


@dataclass(frozen=True)
class Page:
    page: int | None
    text: str


class NoTextError(Exception):
    pass


def _check_docx_size(path: Path) -> None:
    """A 25 MB zip can hide gigabytes of XML; refuse it before parsing."""
    with zipfile.ZipFile(path) as archive:
        expanded = sum(info.file_size for info in archive.infolist())
    if expanded > DOCX_EXPANDED_LIMIT:
        raise ValueError("document expands beyond the size limit")


def extract(path: Path) -> list[Page]:
    ext = path.suffix.lower()
    if ext == ".pdf":
        with fitz.open(path) as doc:
            pages = [Page(i, page.get_text()) for i, page in enumerate(doc, start=1)]
    elif ext == ".docx":
        _check_docx_size(path)
        doc = Docx(str(path))
        text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        pages = [Page(None, text)]
    elif ext == ".txt":
        pages = [Page(None, path.read_text(encoding="utf-8", errors="replace"))]
    else:
        raise ValueError(f"Unsupported file type: {ext}")

    if sum(len(p.text.strip()) for p in pages) < 50:
        raise NoTextError("no extractable text")
    return pages
