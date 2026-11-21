import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import fitz
from docx import Document as Docx

from app.config import settings

DOCX_EXPANDED_LIMIT = settings.docx_expanded_bytes
TXT_BLOCK = 64 * 1024
DOCX_GROUP = 32 * 1024
MIN_CHARS = 50


@dataclass(frozen=True)
class Page:
    page: int | None
    text: str


class NoTextError(Exception):
    pass


class TooBigError(Exception):
    pass


def _check_chars(total: int) -> None:
    if total > settings.max_doc_chars:
        raise TooBigError("document exceeds the character limit")


def _check_docx_size(path: Path) -> None:
    """A 25 MB zip can hide gigabytes of XML; refuse it before parsing."""
    with zipfile.ZipFile(path) as archive:
        expanded = sum(info.file_size for info in archive.infolist())
    if expanded > DOCX_EXPANDED_LIMIT:
        raise ValueError("document expands beyond the size limit")


def iter_pages(path: Path) -> Iterator[Page]:
    ext = path.suffix.lower()
    total = 0

    if ext == ".pdf":
        with fitz.open(path) as doc:
            if len(doc) > settings.max_doc_pages:
                raise TooBigError("document exceeds the page limit")
            for number, page in enumerate(doc, start=1):
                text = page.get_text()
                total += len(text.strip())
                _check_chars(total)
                yield Page(number, text)
    elif ext == ".docx":
        _check_docx_size(path)
        doc = Docx(str(path))
        group: list[str] = []
        size = 0
        for paragraph in doc.paragraphs:
            if not paragraph.text.strip():
                continue
            group.append(paragraph.text)
            size += len(paragraph.text) + 1
            total += len(paragraph.text)
            _check_chars(total)
            if size >= DOCX_GROUP:
                yield Page(None, "\n".join(group))
                group, size = [], 0
        if group:
            yield Page(None, "\n".join(group))
    elif ext == ".txt":
        with path.open(encoding="utf-8", errors="replace") as handle:
            group = []
            size = 0
            for line in handle:
                group.append(line)
                size += len(line)
                total += len(line)
                _check_chars(total)
                if size >= TXT_BLOCK:
                    yield Page(None, "".join(group))
                    group, size = [], 0
            if group:
                yield Page(None, "".join(group))
    else:
        raise ValueError(f"Unsupported file type: {ext}")

    if total < MIN_CHARS:
        raise NoTextError("no extractable text")


def extract(path: Path) -> list[Page]:
    """List form for tests and small files; the pipeline streams instead."""
    return list(iter_pages(path))
